"""First-run wizard endpoints — status + completion + reset.

Backs the Phase 2 frontend wizard that ships a scheduler profile on first
launch. Three endpoints:

- ``GET  /api/v1/system/setup/status``   — wizard flag + hardware benchmark
- ``POST /api/v1/system/setup/complete`` — apply chosen profile, persist flag
- ``POST /api/v1/system/setup/reset``    — clear the flag (QA / dev)
"""

from __future__ import annotations

import logging
import math
import os
from pathlib import Path

from flask import jsonify, request

from db.repositories import get_config_entry, save_config_entry
from routes.system import bp
from services.scheduler_profile import apply_profile, recommend_profile

logger = logging.getLogger(__name__)

# cgroup v2 mount point; a container's own limits live in its root.
CGROUP_ROOT = Path("/sys/fs/cgroup")

try:
    import psutil

    _HAS_PSUTIL = True
except ImportError:  # pragma: no cover — psutil is a standard dependency
    _HAS_PSUTIL = False


def _read_cgroup(name: str) -> list[str]:
    """Fields of a cgroup v2 limit file; empty when there is none."""
    try:
        return (CGROUP_ROOT / name).read_text(encoding="ascii").split()
    except (OSError, UnicodeDecodeError):
        return []


def _detect_cpu_count() -> int:
    """CPUs this process may use: affinity mask and cgroup quota, else the host's."""
    if hasattr(os, "sched_getaffinity"):
        cpus = len(os.sched_getaffinity(0)) or 2
    else:  # not available on Windows and macOS
        cpus = os.cpu_count() or 2

    fields = _read_cgroup("cpu.max")  # "<quota> <period>", quota may be "max"
    if len(fields) == 2 and all(f.isdigit() for f in fields) and int(fields[1]) > 0:
        cpus = min(cpus, max(1, math.ceil(int(fields[0]) / int(fields[1]))))
    return cpus


def _detect_ram_gb() -> float:
    """RAM in GB (1 decimal): the cgroup limit if below the host's. Falls back to 2.0."""
    if not _HAS_PSUTIL:
        return 2.0
    try:
        total = psutil.virtual_memory().total
        limit = _read_cgroup("memory.max")  # bytes or "max"
        if limit and limit[0].isdigit():
            total = min(total, int(limit[0]))
        return round(total / (1024**3), 1)
    except Exception as e:  # noqa: BLE001
        logger.debug("RAM detection failed: %s", e)
        return 2.0


def _wizard_completed() -> bool:
    """Read the persisted flag, tolerating any string/bool representation."""
    raw = get_config_entry("setup_wizard_completed")
    if raw is None:
        return False
    return str(raw).strip().lower() in ("true", "1", "yes")


@bp.route("/system/setup/status", methods=["GET"])
def get_setup_status():
    """Return wizard-completion flag + hardware benchmark for profile recommendation.

    ---
    get:
      tags:
        - System
      summary: First-run wizard status + hardware detection
      description: >
        Reports whether the first-run wizard has been completed and returns a
        hardware benchmark (CPU/RAM) plus the profile that best matches the
        detected specs. The frontend uses this to show the wizard at most once
        and to pre-select a recommendation.
      security:
        - apiKeyAuth: []
      responses:
        200:
          description: Wizard status + recommended profile
    """
    cpu = _detect_cpu_count()
    ram = _detect_ram_gb()
    return jsonify(
        {
            "wizard_completed": _wizard_completed(),
            "scheduler_profile": get_config_entry("scheduler_profile") or None,
            "benchmark": {
                "cpu_count": cpu,
                "ram_gb": ram,
                "recommended_profile": recommend_profile(cpu, ram),
            },
        }
    )


@bp.route("/system/setup/complete", methods=["POST"])
def complete_setup():
    """Apply the chosen profile and mark the wizard as completed.

    ---
    post:
      tags:
        - System
      summary: Apply chosen scheduler profile and mark wizard done
      description: >
        Persists every setting prescribed by the chosen profile, records the
        profile name itself, and sets setup_wizard_completed=true. Triggers a
        settings-cache reload so in-process readers see the new values
        immediately.
      security:
        - apiKeyAuth: []
      responses:
        200:
          description: Profile applied
        400:
          description: Unknown profile
    """
    data = request.get_json(silent=True) or {}
    profile = data.get("profile", "")
    # ``profile`` flows from a JSON body so the client could send any
    # value type. ``apply_profile()`` does ``profile not in PROFILES``
    # which raises TypeError for unhashable values (list, dict) — that
    # used to fall through to the generic 500 handler. A type check up
    # front returns a clean 400 with the same shape ValueError uses.
    if not isinstance(profile, str):
        return jsonify({"error": "profile must be a string"}), 400
    try:
        settings_to_apply = apply_profile(profile)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400  # user-facing-error

    # Persist each setting the profile prescribes
    for key, value in settings_to_apply.items():
        save_config_entry(key, str(value))

    # Persist the profile name itself + the completion flag
    save_config_entry("scheduler_profile", profile)
    save_config_entry("setup_wizard_completed", "true")

    # Settings cache may need refresh so in-process readers see the new values.
    # Pass the FULL set of DB overrides — a bare reload_settings() rebuilds UI
    # fields from defaults only (see config_singleton.reload_settings: the
    # override overlay is skipped when overrides is None), which would wipe the
    # profile we just saved AND every other configured UI setting from memory
    # until the next config write or restart.
    try:
        from config import reload_settings
        from db.config import get_all_config_entries

        reload_settings(get_all_config_entries())
    except Exception as e:  # noqa: BLE001
        logger.debug("reload_settings after wizard completion failed: %s", e)

    return jsonify({"ok": True, "applied": settings_to_apply, "profile": profile})


@bp.route("/system/setup/reset", methods=["POST"])
def reset_setup():
    """Reset the wizard flag so it shows again on next session. Dev/QA only.

    ---
    post:
      tags:
        - System
      summary: Clear the wizard-completed flag (QA)
      description: >
        Clears setup_wizard_completed so the wizard is shown again. Intended
        for QA — no guard beyond the existing API-key auth middleware.
      security:
        - apiKeyAuth: []
      responses:
        200:
          description: Flag cleared
    """
    save_config_entry("setup_wizard_completed", "false")
    return jsonify({"ok": True})
