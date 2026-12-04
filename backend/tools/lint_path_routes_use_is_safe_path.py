"""AST linter (REPORT ONLY) — routes that take a file path but never call is_safe_path.

Forgejo #10. For every function under ``routes/`` that is decorated as a route
and reads a request value named like a path (``path``, ``file_path``,
``video_path``, ``directory``, ``folder`` ... — as a JSON/query/form key or as a
URL parameter), the body must call ``is_safe_path`` or a helper that wraps it.
Wrappers are discovered automatically: any function in the backend whose body
calls ``is_safe_path`` (one level of indirection is followed repeatedly until
the set stops growing).

Heuristic by design: it cannot tell a path that is only echoed or stored from
one that touches the disk, so every finding is a *candidate* to read, not a
proven hole. The linter therefore exits 0 and only prints the candidates.
Pass ``--strict`` to turn candidates into exit code 1 (not used in CI yet).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

PATH_KEYS = {
    "path",
    "file_path",
    "filepath",
    "video_path",
    "subtitle_path",
    "directory",
    "folder",
    "folder_path",
    "directory_path",
    "dir_path",
    "output_path",
    "input_path",
    "source_path",
    "target_path",
}
ROUTE_METHODS = {"route", "get", "post", "put", "delete", "patch"}
GATE = "is_safe_path"
_SKIP_DIR_PARTS = {"venv", ".venv", "site-packages", "__pycache__", "node_modules", "tests"}


def _py_files(root: Path):
    for py in sorted(root.rglob("*.py")):
        if set(py.parts) & _SKIP_DIR_PARTS:
            continue
        yield py


def _parse(py: Path) -> ast.AST | None:
    try:
        return ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
    except (SyntaxError, UnicodeDecodeError):
        return None


def _called_names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            if isinstance(sub.func, ast.Name):
                names.add(sub.func.id)
            elif isinstance(sub.func, ast.Attribute):
                names.add(sub.func.attr)
    return names


def find_gate_helpers(root: Path) -> set[str]:
    """Names of functions that call is_safe_path, directly or through another helper."""
    funcs: dict[str, set[str]] = {}
    for py in _py_files(root):
        tree = _parse(py)
        if tree is None:
            continue
        # Module-level functions only: a method named like a wrapper (``get``,
        # ``__init__`` ...) would otherwise turn half the codebase into a "gate".
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                funcs.setdefault(node.name, set()).update(_called_names(node))
    gates = {GATE}
    changed = True
    while changed:
        changed = False
        for name, calls in funcs.items():
            if name not in gates and calls & gates:
                gates.add(name)
                changed = True
    return gates


def _is_route(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in func.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Attribute) and target.attr in ROUTE_METHODS:
            return True
    return False


def _path_inputs(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """Path-like request values the function reads (keys, subscripts, URL params)."""
    found: list[str] = []
    for arg in func.args.args + func.args.kwonlyargs:
        if arg.arg in PATH_KEYS:
            found.append(arg.arg)
    for sub in ast.walk(func):
        if (
            isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Attribute)
            and sub.func.attr == "get"
            and sub.args
            and isinstance(sub.args[0], ast.Constant)
            and sub.args[0].value in PATH_KEYS
        ):
            found.append(sub.args[0].value)
        elif (
            isinstance(sub, ast.Subscript)
            and isinstance(sub.slice, ast.Constant)
            and sub.slice.value in PATH_KEYS
        ):
            found.append(sub.slice.value)
    return sorted(set(found))


def scan(root: Path) -> list[tuple[Path, int, str, list[str]]]:
    """Return (file, line, function, path inputs) for routes without a gate call."""
    gates = find_gate_helpers(root)
    routes_dir = root / "routes"
    findings: list[tuple[Path, int, str, list[str]]] = []
    for py in _py_files(routes_dir if routes_dir.is_dir() else root):
        tree = _parse(py)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not _is_route(node):
                continue
            inputs = _path_inputs(node)
            if inputs and not (_called_names(node) & gates):
                findings.append((py, node.lineno, node.name, inputs))
    return findings


def main(argv: list[str]) -> int:
    strict = "--strict" in argv
    args = [a for a in argv[1:] if not a.startswith("--")]
    root = Path(args[0]) if args else Path(__file__).resolve().parent.parent
    findings = scan(root)
    if not findings:
        print(f"path-routes linter: clean ({root})")
        return 0
    print(f"path-routes linter: {len(findings)} candidate(s) without is_safe_path (report only):")
    for path, line, func, inputs in findings:
        print(f"  {path.relative_to(root)}:{line}: {func}  reads {', '.join(inputs)}")
    return 1 if strict else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv))
