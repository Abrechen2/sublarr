"""Forgejo #37 — a revived item's first search asks only the provider that
triggered the revive, so enabling SubDL does not spend OpenSubtitles quota."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from db.models.core import WantedItem
from db.repositories.wanted import WantedRepository
from extensions import db


def _seed(**kw):
    now = datetime.now(UTC)
    base = {
        "item_type": "episode",
        "title": "t",
        "file_path": "/x.mkv",
        "status": "wanted",
        "search_count": 3,
        "target_language": "de",
        "added_at": now,
        "updated_at": now,
    }
    base.update(kw)
    row = WantedItem(**base)
    db.session.add(row)
    db.session.commit()
    return row


class _Prov:
    def __init__(self, languages):
        self.languages = set(languages)


class _Manager:
    def __init__(self, providers):
        self._p = providers

    def get_provider(self, name):
        return self._p.get(name)


def _settings(**kw):
    base = {
        "wanted_max_search_attempts": 3,
        "wanted_adaptive_backoff_enabled": True,
        "wanted_revive_max_per_run": 200,
        "wanted_revive_targeted": True,
    }
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture
def revive_env(app_ctx, monkeypatch):
    from services import wanted_revive

    state = {"settings": _settings(), "manager": _Manager({"subdl": _Prov({"de", "en"})})}
    monkeypatch.setattr("config.peek_settings", lambda: state["settings"])
    monkeypatch.setattr("providers.get_provider_manager", lambda: state["manager"])
    state["mod"] = wanted_revive
    return state


def _providers_of(row):
    db.session.refresh(row)
    return json.loads(row.revive_providers) if row.revive_providers else None


class TestReviveStoresProviders:
    def test_provider_change_records_the_trigger(self, revive_env):
        row = _seed(file_path="/a.mkv")
        try:
            assert revive_env["mod"].revive_after_provider_change(["subdl"]) == 1
            assert _providers_of(row) == ["subdl"]
            assert row.search_count == 0
        finally:
            db.session.delete(row)
            db.session.commit()

    def test_age_revive_records_nothing(self, revive_env):
        row = _seed(file_path="/b.mkv", last_search_at=datetime(2020, 1, 1, tzinfo=UTC))
        revive_env["settings"] = _settings(wanted_revive_exhausted_after_days=30)
        try:
            assert revive_env["mod"].revive_exhausted_by_age() == 1
            assert _providers_of(row) is None
        finally:
            db.session.delete(row)
            db.session.commit()

    def test_switch_off_stores_nothing(self, revive_env):
        revive_env["settings"] = _settings(wanted_revive_targeted=False)
        row = _seed(file_path="/c.mkv")
        try:
            assert revive_env["mod"].revive_after_provider_change(["subdl"]) == 1
            assert _providers_of(row) is None
        finally:
            db.session.delete(row)
            db.session.commit()

    def test_items_the_provider_cannot_serve_stay_parked(self, revive_env):
        """Smaller first step: target language outside provider.languages."""
        ja = _seed(file_path="/ja.mkv", target_language="ja")
        de = _seed(file_path="/de.mkv", target_language="de")
        try:
            assert revive_env["mod"].revive_after_provider_change(["subdl"]) == 1
            db.session.refresh(ja)
            assert ja.search_count == 3
            assert _providers_of(de) == ["subdl"]
        finally:
            for r in (ja, de):
                db.session.delete(r)
            db.session.commit()

    def test_unknown_provider_instance_does_not_block_the_revive(self, revive_env):
        row = _seed(file_path="/u.mkv", target_language="ja")
        try:
            assert revive_env["mod"].revive_after_provider_change(["ghost"]) == 1
            assert _providers_of(row) == ["ghost"]
        finally:
            db.session.delete(row)
            db.session.commit()


class TestRestrictQuery:
    def _q(self, allowed=None):
        return SimpleNamespace(allowed_providers=list(allowed or []))

    def test_restricts_to_the_revive_providers(self, revive_env):
        from services.wanted_revive import targeted_providers

        revive_env["manager"] = _Manager({"subdl": _Prov({"de"}), "opensubtitles": _Prov({"de"})})
        item = {"revive_providers": json.dumps(["subdl"])}
        assert targeted_providers(item, profile_allowed=[]) == ["subdl"]

    def test_profile_list_is_intersected(self, revive_env):
        from services.wanted_revive import targeted_providers

        revive_env["manager"] = _Manager({"subdl": _Prov({"de"}), "x": _Prov({"de"})})
        item = {"revive_providers": json.dumps(["subdl", "x"])}
        assert targeted_providers(item, profile_allowed=["x", "opensubtitles"]) == ["x"]

    def test_no_usable_provider_falls_back(self, revive_env):
        from services.wanted_revive import targeted_providers

        item = {"revive_providers": json.dumps(["gone"])}
        assert targeted_providers(item, profile_allowed=[]) is None
        # profile excludes it entirely
        item = {"revive_providers": json.dumps(["subdl"])}
        assert targeted_providers(item, profile_allowed=["opensubtitles"]) is None

    def test_none_without_field_or_with_switch_off(self, revive_env):
        from services.wanted_revive import targeted_providers

        assert targeted_providers({}, profile_allowed=[]) is None
        revive_env["settings"] = _settings(wanted_revive_targeted=False)
        item = {"revive_providers": json.dumps(["subdl"])}
        assert targeted_providers(item, profile_allowed=[]) is None

    def test_corrupt_json_is_ignored(self, revive_env):
        from services.wanted_revive import targeted_providers

        assert targeted_providers({"revive_providers": "{nope"}, profile_allowed=[]) is None


class TestFinishTargetedPass:
    def test_not_found_clears_and_parks_again(self, revive_env):
        from services.wanted_revive import finish_targeted_pass

        row = _seed(
            file_path="/m.mkv",
            search_count=1,
            failure_kind="no_result",
            revive_providers=json.dumps(["subdl"]),
        )
        try:
            finish_targeted_pass(row.id)
            db.session.refresh(row)
            assert row.revive_providers is None
            assert row.search_count >= 3
            assert row.failure_kind == "no_result"
            assert row.retry_after is None
            from services.wanted_search_filters import is_exhausted

            assert is_exhausted(
                search_count=row.search_count,
                failure_kind=row.failure_kind,
                retry_after=row.retry_after,
                max_attempts=3,
            )
        finally:
            db.session.delete(row)
            db.session.commit()

    def test_provider_error_keeps_the_target(self, revive_env):
        """No provider answered, so the targeted pass has not happened yet."""
        from services.wanted_revive import finish_targeted_pass

        row = _seed(
            file_path="/e.mkv",
            search_count=0,
            failure_kind="provider_error",
            revive_providers=json.dumps(["subdl"]),
        )
        try:
            finish_targeted_pass(row.id)
            assert _providers_of(row) == ["subdl"]
        finally:
            db.session.delete(row)
            db.session.commit()

    def test_missing_row_is_a_noop(self, revive_env):
        from services.wanted_revive import finish_targeted_pass

        finish_targeted_pass(999999)


def test_decision_log_names_the_targeted_pass():
    import decision_log

    log = decision_log.start({"id": 1})
    try:
        decision_log.targeted_pass(["subdl"])
        assert log.to_dict()["targeted_providers"] == ["subdl"]
    finally:
        decision_log.finish()


def test_search_flipped_item_queries_only_the_revived_provider(revive_env, monkeypatch, tmp_path):
    flow_file = tmp_path / "flow.mkv"
    flow_file.write_bytes(b"x")
    """Acceptance: first search after a revive asks only the added provider."""
    from wanted_search import process

    revive_env["manager"] = _Manager({"subdl": _Prov({"de"}), "opensubtitles": _Prov({"de"})})
    seen = []

    def fake_steps(ctx):
        seen.append(
            (list(ctx["query"].allowed_providers), list(ctx["source_query"].allowed_providers))
        )
        return {"wanted_id": ctx["item_id"], "status": "not_found"}

    monkeypatch.setattr(process, "_run_search_steps", fake_steps)
    monkeypatch.setattr(process, "_item_source_language", lambda item, s: "en")
    monkeypatch.setattr(
        process,
        "build_query_from_wanted",
        lambda item: SimpleNamespace(
            allowed_providers=[], languages=[], full_only=False, scoring_preset="", hi_preference=""
        ),
    )
    row = _seed(
        file_path=str(flow_file),
        search_count=0,
        revive_providers=json.dumps(["subdl"]),
    )
    try:
        item = WantedRepository().get_wanted_item(row.id)
        settings = SimpleNamespace(
            decision_log_enabled=False,
            wanted_auto_translate=True,
            target_language="de",
            wanted_revive_targeted=True,
        )
        process._search_flipped_item(
            item,
            row.id,
            "de",
            {"enabled_providers": []},
            settings,
            auto_translate=None,
            dry_run=False,
            allow_translate_fallback=True,
            defer_translation=False,
            target_on_disk_is_mt=False,
        )
        assert seen == [(["subdl"], ["subdl"])]
    finally:
        db.session.delete(row)
        db.session.commit()


class TestASecondProviderIsNotLost:
    """Codex review of 1.24.0, finding 3: a trigger arriving before or during the pass."""

    def test_a_second_activation_before_the_search_is_merged(self, revive_env):
        revive_env["manager"] = _Manager({"a": _Prov({"de"}), "b": _Prov({"de"})})
        row = _seed(file_path="/two.mkv")
        try:
            revive_env["mod"].revive_after_provider_change(["a"])
            assert _providers_of(row) == ["a"]
            revive_env["mod"].revive_after_provider_change(["b"])
            assert _providers_of(row) == ["a", "b"]
        finally:
            db.session.delete(row)
            db.session.commit()

    def test_a_merged_provider_that_cannot_serve_the_item_is_not_added(self, revive_env):
        revive_env["manager"] = _Manager({"a": _Prov({"de"}), "b": _Prov({"fr"})})
        row = _seed(file_path="/two2.mkv")
        try:
            revive_env["mod"].revive_after_provider_change(["a"])
            revive_env["mod"].revive_after_provider_change(["b"])
            assert _providers_of(row) == ["a"]
        finally:
            db.session.delete(row)
            db.session.commit()

    def test_a_provider_added_during_the_pass_is_searched_next(self, revive_env):
        """The pass queried only A; B arrived meanwhile and has not been asked yet."""
        from services.wanted_revive import finish_targeted_pass

        row = _seed(
            file_path="/mid.mkv",
            search_count=1,
            failure_kind="no_result",
            revive_providers=json.dumps(["a", "b"]),
        )
        try:
            finish_targeted_pass(row.id, used=["a"])
            db.session.refresh(row)
            assert json.loads(row.revive_providers) == ["b"]
            assert row.search_count == 0  # back in rotation for the B pass
            assert row.failure_kind is None
        finally:
            db.session.delete(row)
            db.session.commit()

    def test_when_everything_was_asked_the_item_is_parked_as_before(self, revive_env):
        from services.wanted_revive import finish_targeted_pass

        row = _seed(
            file_path="/all.mkv",
            search_count=1,
            failure_kind="no_result",
            revive_providers=json.dumps(["a"]),
        )
        try:
            finish_targeted_pass(row.id, used=["a"])
            db.session.refresh(row)
            assert row.revive_providers is None
            assert row.search_count >= 3
        finally:
            db.session.delete(row)
            db.session.commit()
