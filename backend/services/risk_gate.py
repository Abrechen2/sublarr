"""Server-side risk acknowledgement for settings and actions that change library data.

The UI shows a red "use at your own risk" dialog before it switches such a setting on.
That is not enough: an AI agent or a script talks to the API directly. Every setting
registered here is therefore refused with HTTP 409 ``risk_ack_required`` when a request
switches it from off to on (or raises ``cleanup_signs_removal_level`` above ``off``)
without ``"acknowledge_risk": true`` in the body. Real (non dry-run) runs of the
destructive repair jobs need the same flag. Turning a setting off, or saving a value
that stays on, never asks.

``DESTRUCTIVE_SETTINGS`` is the single source of truth; a test keeps it equal to the
frontend list ``DANGER_SETTING_KEYS``. No routes imports: services and routes may use it.
"""

from __future__ import annotations

from dataclasses import dataclass

CODE = "risk_ack_required"
ACK_FIELD = "acknowledge_risk"
EXAMPLES_URL = "/api/v1/automation/examples?kind={key}"

_RETENTION_TRASH = (
    "Removed or replaced data is only kept as a backup until the trash retention runs out; "
    "after that it is gone for good."
)
_RETENTION_BACKUP = (
    "The original is kept once as a backup next to the file (.sublarr/backups) and can be "
    "restored until the backup is overwritten or deleted."
)

_OFF_LEVEL_VALUES = frozenset({"", "off", "none", "false", "0"})
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


@dataclass(frozen=True)
class Risk:
    """What a setting does to library data once it is on."""

    changes: str
    retention: str = _RETENTION_TRASH

    def warning(self) -> str:
        return (
            f"USE AT YOUR OWN RISK. {self.changes} {self.retention} "
            f'Retry with "{ACK_FIELD}": true only after the owner has seen real examples '
            "from their library and confirmed."
        )


DESTRUCTIVE_SETTINGS: dict[str, Risk] = {
    "embedded_sweep_allow_remove": Risk(
        "The cleanup sweep remuxes subtitle tracks of unwanted languages out of video files."
    ),
    "audio_cleanup_allow_remove": Risk(
        "Audio cleanup remuxes audio tracks whose language is not on the keep list out of "
        "video files."
    ),
    "embedded_extract_remove_from_container": Risk(
        "After extracting a subtitle track it is remuxed out of the video file."
    ),
    "cleanup_foreign_tracks_default": Risk(
        "Subtitle tracks of foreign languages are removed from the video containers by default."
    ),
    "foreign_track_sweep_enabled": Risk(
        "A scheduled sweep remuxes foreign-language subtitle tracks out of video files."
    ),
    "auto_cleanup_after_extract": Risk(
        "After every extraction, subtitle files of other languages and redundant formats are "
        "moved to the trash."
    ),
    "auto_process_hi_removal": Risk(
        "Every processed subtitle is rewritten without hearing-impaired notes such as [music].",
        _RETENTION_BACKUP,
    ),
    "auto_process_credit_removal": Risk(
        "Every processed subtitle is rewritten without staff-credit lines.", _RETENTION_BACKUP
    ),
    "auto_process_common_fixes": Risk(
        "Every processed subtitle is rewritten with common fixes (spacing, punctuation, "
        "encoding artefacts).",
        _RETENTION_BACKUP,
    ),
    "upgrade_quarantine_sidecars": Risk(
        "On an upgrade the existing subtitle file next to the video is replaced and moved to "
        "quarantine."
    ),
    "sign_cue_auto_clean": Risk(
        "After each scan, detected sign and caption lines are deleted from subtitle files.",
        _RETENTION_BACKUP,
    ),
    "cleanup_signs_removal_level": Risk(
        "Depending on the level, cleanup deletes sign, forced and song lines from subtitles.",
        _RETENTION_BACKUP,
    ),
    "auto_repair_enabled": Risk(
        "Downloads and sidecars with wrong timing are shifted or refused, and signs/credits-only "
        "sidecars are treated as missing and replaced."
    ),
    "subtitle_health_auto_fix": Risk(
        "The nightly health sweep rewrites sidecars on its own (escape-code repair, "
        "re-encoding to UTF-8).",
        _RETENTION_TRASH,
    ),
    "duplicate_dialogue_mode": Risk(
        "A weekly scan moves subtitle files that enough witnesses call foreign to another "
        "episode into the subtitle trash and searches the language again.",
        _RETENTION_TRASH,
    ),
    "auto_sync_reference_repair": Risk(
        "An offset rejected by audio sync may be applied automatically after verification against embedded dialogue.",
        _RETENTION_BACKUP,
    ),
    "auto_sync_after_download": Risk(
        "Every downloaded subtitle is re-timed against the video and rewritten in place.",
        _RETENTION_BACKUP,
    ),
}


def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUE_VALUES


def is_on(key: str, value: object) -> bool:
    """Whether ``value`` switches ``key`` on (for the level: anything but ``off``)."""
    if key == "duplicate_dialogue_mode":
        return str(value).strip().lower() == "auto"
    if key == "cleanup_signs_removal_level":
        return str(value).strip().lower() not in _OFF_LEVEL_VALUES
    return _truthy(value)


def acknowledged(body: object) -> bool:
    """True only for a JSON ``true`` (not the string ``"true"``)."""
    return isinstance(body, dict) and body.get(ACK_FIELD) is True


def risk_payload(key: str) -> dict:
    """The 409 body: readable by a person and by an AI client."""
    risk = DESTRUCTIVE_SETTINGS[key]
    return {
        "error": "risk acknowledgement required",
        "code": CODE,
        "setting": key,
        "warning": risk.warning(),
        "changes": risk.changes,
        "retention": risk.retention,
        "examples_url": EXAMPLES_URL.format(key=key),
    }


def first_unacknowledged_switch_on(incoming: dict, current: dict | None = None) -> str | None:
    """The first registered key in ``incoming`` that goes from off to on, else None.

    ``current`` maps key -> stored value; a key missing there counts as off.
    """
    current = current or {}
    for key, value in incoming.items():
        if (
            key in DESTRUCTIVE_SETTINGS
            and is_on(key, value)
            and not is_on(key, current.get(key, ""))
        ):
            return key
    return None


def current_values() -> dict:
    """The effective value of every registered setting (defaults, environment, database)."""
    from config import get_settings

    settings = get_settings()
    return {key: getattr(settings, key, False) for key in DESTRUCTIVE_SETTINGS}


def refusal_for_write(body: dict) -> dict | None:
    """The 409 payload when a settings write switches a registered setting on unacknowledged."""
    if acknowledged(body):
        return None
    key = first_unacknowledged_switch_on(body, current_values())
    return risk_payload(key) if key else None
