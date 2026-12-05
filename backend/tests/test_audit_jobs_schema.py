"""A stored audit result from an older build is dropped, not served to the panels."""

from __future__ import annotations

import json

from services import audit_jobs


def _job_with_file(tmp_path, payload):
    job = audit_jobs.AuditJob("language_agreement")
    path = tmp_path / "cache" / "language_agreement_result.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(payload))
    job._result_path = lambda: str(path)  # type: ignore[method-assign]
    return job


def test_a_result_without_the_current_schema_is_ignored(tmp_path):
    old = {"params": {}, "finished_at": "x", "result": {"findings": [{"sidecar_a": "/a"}]}}
    job = _job_with_file(tmp_path, old)
    assert job.state()["last"] is None


def test_a_result_of_the_current_schema_is_served(tmp_path):
    current = {
        "schema": audit_jobs.RESULT_SCHEMA,
        "params": {},
        "finished_at": "x",
        "result": {"findings": []},
    }
    job = _job_with_file(tmp_path, current)
    assert job.state()["last"]["result"] == {"findings": []}
