"""Backend presets must not point at retired model ids (GitHub #258)."""

from routes.translate._helpers import BACKEND_TEMPLATES

RETIRED = {"claude-3-haiku-20240307", "gemini-1.5-flash", "gemini-2.5-pro"}


def test_no_preset_uses_a_retired_model():
    used = {t["config_defaults"].get("model") for t in BACKEND_TEMPLATES}
    assert not used & RETIRED


def test_claude_haiku_preset_is_current():
    preset = next(t for t in BACKEND_TEMPLATES if t["name"] == "claude_haiku")
    assert preset["config_defaults"]["model"] == "claude-haiku-5-5"
