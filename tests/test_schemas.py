"""Schema, fixture and policy-sync tests — no network."""
import json
import re

import jsonschema
import pytest
from jsonschema import Draft202012Validator

from arcvault_common import ROOT, load_json, policy_engine, provider_schema, seed_policy

SCHEMAS = ["inbound_request", "support_triage_llm_output", "support_ticket"]


@pytest.mark.parametrize("name", SCHEMAS)
def test_schema_is_valid_draft_2020_12(name):
    Draft202012Validator.check_schema(load_json(f"schemas/{name}.schema.json"))


def test_llm_schema_is_strict_mode_compatible():
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node.get("additionalProperties") is False
                assert set(node["required"]) == set(node["properties"])
            for v in node.values():
                walk(v)
    walk(provider_schema(load_json("schemas/support_triage_llm_output.schema.json")))


def test_original_fixture_is_complete_and_valid_inbound():
    fx = load_json("data/original_sample_requests.json")["requests"]
    assert [r["request_id"] for r in fx] == [f"REQ-00{i}" for i in range(1, 6)]
    schema = load_json("schemas/inbound_request.schema.json")
    for r in fx:
        jsonschema.validate({"source": r["source"], "message": r["message"]}, schema)


def test_seed_sql_matches_code_policy():
    sql = (ROOT / "database" / "seed.sql").read_text(encoding="utf-8")
    p = seed_policy()
    assert "'confidence_threshold', 0.70" in sql
    assert f"'billing_discrepancy_threshold_cents', {p['billing_discrepancy_threshold_cents']}" in sql
    for cat, q in p["category_queue_map"].items():
        assert re.search(rf"'{re.escape(cat)}',\s*'{q}'", sql), cat


def test_mock_validator_rejects_bad_outputs(llm):
    bad = llm(category="Billing", confidence_score=1.5)
    del bad["summary"]
    errs = policy_engine({"op": "validate", "output": bad})["errors"]
    assert any("category" in e for e in errs) and any("confidence" in e for e in errs) and any("summary" in e for e in errs)
    assert policy_engine({"op": "validate", "output": llm()})["errors"] == []
    assert policy_engine({"op": "validate", "output": "not json"})["errors"]
