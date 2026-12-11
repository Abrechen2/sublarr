"""Setup wizard batch: hardware detection under container limits, the saved
profile in the setup status, a safety margin that applies without a restart,
local/cloud backend flag and the global default backend without a profile."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from routes.system import setup


def _cgroup(tmp_path, cpu: str | None = None, memory: str | None = None):
    if cpu is not None:
        (tmp_path / "cpu.max").write_text(cpu + "\n")
    if memory is not None:
        (tmp_path / "memory.max").write_text(memory + "\n")
    return patch.object(setup, "CGROUP_ROOT", tmp_path)


@pytest.mark.parametrize(
    ("cpu_max", "expected"),
    [("200000 100000", 2), ("150000 100000", 2), ("max 100000", 12), ("garbage", 12), (None, 12)],
)
def test_cpu_count_honours_affinity_and_cgroup_quota(tmp_path, cpu_max, expected):
    with (
        _cgroup(tmp_path, cpu=cpu_max),
        patch("os.sched_getaffinity", return_value=set(range(12)), create=True),
    ):
        assert setup._detect_cpu_count() == expected


@pytest.mark.parametrize(
    ("memory_max", "expected"),
    [(str(2 * 1024**3), 2.0), ("max", 32.0), (None, 32.0), (str(64 * 1024**3), 32.0)],
)
def test_ram_honours_the_cgroup_limit(tmp_path, memory_max, expected):
    with _cgroup(tmp_path, memory=memory_max), patch("psutil.virtual_memory") as vm:
        vm.return_value.total = 32 * 1024**3
        assert setup._detect_ram_gb() == expected


def test_an_8gb_machine_that_reports_less_gets_the_aggressive_profile():
    from services.scheduler_profile import recommend_profile

    assert recommend_profile(8, 7.6) == "aggressive"
    assert recommend_profile(8, 7.4) == "balanced"


def test_status_returns_the_saved_profile(client):
    assert client.get("/api/v1/system/setup/status").get_json()["scheduler_profile"] is None
    client.post("/api/v1/system/setup/complete", json={"profile": "light"})
    assert client.get("/api/v1/system/setup/status").get_json()["scheduler_profile"] == "light"


def test_a_new_safety_margin_applies_without_a_restart(client):
    from services.provider_budget import get_budget_manager, reset_singleton_for_tests

    reset_singleton_for_tests()
    client.post("/api/v1/system/setup/complete", json={"profile": "balanced"})
    assert get_budget_manager()._safety == 20

    client.post("/api/v1/system/setup/complete", json={"profile": "light"})

    assert get_budget_manager()._safety == 40
    reset_singleton_for_tests()


def test_an_explicit_safety_margin_is_not_overridden_by_settings():
    from services.provider_budget import ProviderBudgetManager

    assert ProviderBudgetManager(safety_margin_pct=0)._safety == 0


def test_backends_say_whether_they_run_locally(client):
    backends = client.get("/api/v1/backends").get_json()["backends"]
    local = {b["name"] for b in backends if b["is_local"]}

    assert local == {"ollama", "libretranslate"}


def test_without_a_language_profile_the_global_default_backend_is_used(app_ctx):
    from db.config import save_config_entry
    from translator._helpers import _resolve_backend_for_context

    save_config_entry("translation_default_backend", "deepl")

    assert _resolve_backend_for_context(None, "de")[0] == "deepl"


def test_a_profile_can_be_switched_back_to_the_default_backend(client):
    """What the wizard summary sends when the user picks its backend."""
    created = client.post(
        "/api/v1/language-profiles",
        json={"name": "Own", "target_languages": ["de"], "translation_backend": "ollama"},
    ).get_json()

    resp = client.put(
        f"/api/v1/language-profiles/{created['id']}",
        json={"translation_backend": "", "fallback_chain": []},
    )

    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["translation_backend"] == ""
