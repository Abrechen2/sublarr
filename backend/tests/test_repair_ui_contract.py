"""Prevent new backend events or evidence from silently losing UI support."""

import json
import re
from pathlib import Path

import pytest

from services import agreement_evidence
from services.action_log import UNDO_KINDS

SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"
EVIDENCE = {
    value
    for name, value in vars(agreement_evidence).items()
    if name.startswith("EVIDENCE_") and isinstance(value, str)
}


def _union(module, name):
    text = (SRC / "api" / "system" / f"{module}.ts").read_text(encoding="utf-8")
    match = re.search(rf"export type {name}\s*=\s*((?:\s*\|?\s*['\"][\w-]+['\"])+)", text)
    assert match, f"Could not read the literal union {name}"
    return set(re.findall(r"['\"]([\w-]+)['\"]", match.group(1)))


def test_api_types_cover_every_undo_kind_and_evidence():
    assert _union("activity", "UndoKind") >= UNDO_KINDS
    assert EVIDENCE and _union("repair", "AgreementEvidence") >= EVIDENCE


@pytest.mark.parametrize("language", ["en", "de"])
def test_each_undo_has_a_confirmation(language):
    locale = SRC / "i18n" / "locales" / language
    activity = json.loads((locale / "activity.json").read_text(encoding="utf-8"))
    confirmations = activity["history"]["log"]["undo"]["confirm"]
    for kind in sorted(UNDO_KINDS):
        for part in ("title", "body", "go"):
            assert confirmations.get(kind, {}).get(part, "").strip(), (language, kind, part)
    assert "{{file}}" in confirmations["sidecar_move"]["body"]


@pytest.mark.parametrize("language", ["en", "de"])
def test_evidence_names_and_synopsis_arguments(language):
    locale = SRC / "i18n" / "locales" / language
    common = json.loads((locale / "common.json").read_text(encoding="utf-8"))
    panel = common["repair"]["language_agreement"]
    for code in sorted(EVIDENCE):
        assert panel["evidence"].get(code, "").strip(), (language, code)
    assert set(re.findall(r"{{\s*(\w+)\s*}}", panel.get("against_synopsis", ""))) == {
        "episode",
        "own",
        "other",
    }
