"""Self-test for the path-routes AST linter. Run: `python tools/test_lint_path_routes_use_is_safe_path.py`."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lint_path_routes_use_is_safe_path import main, scan  # noqa: E402

# fmt: off
HELPERS = """
from security_utils import is_safe_path
def check_media(p):
    return is_safe_path(p, "/media")
def outer(p):
    return check_media(p)
class Box:
    def get(self, p):
        return is_safe_path(p, "/media")
"""

ROUTES = """
from helpers import check_media, outer
from security_utils import is_safe_path

@bp.route("/a", methods=["POST"])
def direct(): 
    p = request.get_json().get("file_path")
    if not is_safe_path(p, "/media"):
        return 403

@bp.post("/b")
def via_helper():
    p = request.args.get("path")
    if not check_media(p):
        return 403

@bp.get("/c")
def via_nested_helper():
    p = request.args["video_path"]
    outer(p)

@bp.route("/d")
def url_param_without_gate(file_path):
    return open(file_path).read()

@bp.post("/e")
def json_key_without_gate():
    folder = request.get_json().get("folder")
    return list(folder)

@bp.get("/f")
def no_path_input():
    return request.args.get("q")

@bp.post("/g")
def method_name_collision():
    p = request.get_json().get("path")
    return {}.get(p)

def not_a_route():
    return request.args.get("path")
"""
# fmt: on


def main_test() -> int:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "routes").mkdir()
        (root / "helpers.py").write_text(HELPERS, encoding="utf-8")
        (root / "routes" / "r.py").write_text(ROUTES, encoding="utf-8")
        names = sorted(f[2] for f in scan(root))
        expected = ["json_key_without_gate", "method_name_collision", "url_param_without_gate"]
        if names != expected:
            print(f"FAIL: expected {expected}, got {names}", file=sys.stderr)
            return 1
        if main(["lint", str(root)]) != 0:
            print("FAIL: report-only mode must exit 0", file=sys.stderr)
            return 1
        if main(["lint", str(root), "--strict"]) != 1:
            print("FAIL: --strict must exit 1 on candidates", file=sys.stderr)
            return 1
    print(
        "path-routes linter self-test: ok (3 candidates flagged, helpers followed, report-only exit 0)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main_test())
