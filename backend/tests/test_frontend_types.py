"""Contract checks for the Pydantic models consumed by the frontend."""

import json
import subprocess
import sys
from pathlib import Path

from schemas.api_components import REGISTERED_COMPONENTS, CleanupRule


def test_cleanup_rule_matches_response(client):
    response = client.get("/api/v1/cleanup/rules")
    assert response.status_code == 200
    rules = response.get_json()["rules"]
    assert any(rule["rule_type"] == "signs_cleanup" for rule in rules)
    for rule in rules:
        assert CleanupRule.model_validate(rule, strict=True).model_dump() == rule


def test_export_contains_every_registered_model(client):
    output = subprocess.check_output(
        [sys.executable, "-m", "tools.export_api_components"],
        cwd=Path(__file__).resolve().parents[1],
    )
    schemas = json.loads(output)["components"]["schemas"]
    response = client.get("/api/v1/openapi.json")
    assert response.status_code == 200
    published = response.get_json()["components"]["schemas"]
    for model in REGISTERED_COMPONENTS:
        assert schemas[model.__name__] == published[model.__name__]
