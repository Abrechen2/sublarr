"""Every label the backend sends to the UI has a German text (Forgejo #135).

The UI translates these English strings through
``frontend/src/i18n/serverTexts.de.json``. A new event, post-processing step,
scoring rule, preset or config field without an entry would show up in English.
"""

import ast
import json
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
CATALOG = BACKEND.parent / "frontend" / "src" / "i18n" / "serverTexts.de.json"

SOURCES = (
    "events/catalog.py",
    "post_processing/ops/*.py",
    "wanted_search/penalty_rules.py",
    "translation/*.py",
    "whisper/*.py",
    "mediaserver/*.py",
    "providers/*.py",
)
TEXT_KEYS = {"label", "help", "description"}


def _text(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _labelled_texts(tree: ast.AST):
    """Strings of every dict or class that declares a ``label``."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            entries = {_text(k): v for k, v in zip(node.keys, node.values) if k is not None}
        elif isinstance(node, ast.ClassDef):
            entries = {
                target.id: stmt.value
                for stmt in node.body
                if isinstance(stmt, ast.Assign)
                for target in stmt.targets
                if isinstance(target, ast.Name)
            }
        else:
            continue
        if "label" not in entries:
            continue
        for key in TEXT_KEYS & entries.keys():
            if text := _text(entries[key]):
                yield text


def server_texts() -> set[str]:
    texts: set[str] = set()
    for pattern in SOURCES:
        for path in BACKEND.glob(pattern):
            texts.update(_labelled_texts(ast.parse(path.read_text(encoding="utf-8"))))
    for path in BACKEND.glob("scoring_presets/*.json"):
        texts.add(json.loads(path.read_text(encoding="utf-8"))["description"])
    return texts


def test_every_server_text_has_a_german_entry():
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    assert sorted(server_texts() - catalog.keys()) == []


def _refusal_reasons() -> set[str]:
    """The fixed texts a health fix gives for leaving a file alone."""
    from services.subtitle_health.fixers import common

    reasons = {common.LINKED_FILE, common.LINK_OUTSIDE_MEDIA}
    health = BACKEND / "services" / "subtitle_health"
    for path in [health / "apply.py", *health.glob("fixers/*.py")]:
        if path.name == "rollback.py":  # its answers are not shown next to a finding
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Dict):
                entries = {_text(k): _text(v) for k, v in zip(node.keys, node.values) if k}
                reasons.add(entries.get("reason"))
    return reasons - {None}


def test_every_health_fix_refusal_has_a_german_entry():
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    assert sorted(_refusal_reasons() - catalog.keys()) == []
