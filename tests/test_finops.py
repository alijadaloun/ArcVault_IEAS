"""Deterministic FinOps calculations (same JS as WF-02)."""
import json
import subprocess

from arcvault_common import ROOT


def js(fn, *args, module="finops"):
    p = subprocess.run(["node", str(ROOT / "tests/js_cli.js")], input=json.dumps({"module": module, "fn": fn, "args": list(args)}),
                       capture_output=True, text=True, timeout=30)
    return json.loads(p.stdout)


def row(wf, model, cost, cost_type="SIMULATED", calls=1, tokens=1000, status="SUCCESS", day="2026-12-03", unknown=0):
    return {"day": day, "workflow_name": wf, "model": model, "cost_type": cost_type, "status": status, "calls": calls,
            "input_tokens": tokens, "output_tokens": 0, "total_tokens": tokens, "cost_usd": cost, "unknown_cost_calls": unknown,
            "avg_latency_ms": 1000}


ARCVAULT_DEC = [row("SIM-Support-Copilot", "sim/large-model", "36.400000"),
                row("SIM-Sales-Assistant", "sim/large-model", "22.100000", day="2026-12-08"),
                row("WF-01 Customer Triage", "meta/muse-ember-1.1:free", "0.000000", cost_type="ACTUAL", calls=20)]


def test_over_budget_matches_seeded_scenario():
    r = js("buildFinopsReport", ARCVAULT_DEC, {"budget_usd": "50.00"}, {"company_id": "ARCVAULT", "period": "2026-12"})["result"]
    assert r["budget"] == {"budget_usd": 50.0, "spend_usd": 58.5, "utilization_pct": 117.0, "remaining_usd": -8.5, "status": "OVER_BUDGET"}
    assert r["totals"]["cost_simulated_usd"] == 58.5 and r["totals"]["cost_actual_usd"] == 0
    assert r["alert_required"] is True
    assert {a["code"] for a in r["alerts"]} == {"BUDGET_OVER_BUDGET", "EXCESSIVE_WORKFLOW_USAGE"}
    assert r["by_model"][0] == {"model": "sim/large-model", "calls": 2, "total_tokens": 2000, "cost_usd": 58.5}


def test_thresholds_exact():
    for spend, status in [("39.99", "OK"), ("40.00", "WARNING"), ("45.00", "CRITICAL"), ("50.00", "OVER_BUDGET")]:
        r = js("buildFinopsReport", [row("a", "m", spend), row("b", "m2", "0", calls=0)], {"budget_usd": 50},
               {"company_id": "X", "period": "2026-12"})["result"]
        assert r["budget"]["status"] == status, (spend, r["budget"])


def test_unknown_cost_not_zero_and_no_budget():
    r = js("buildFinopsReport", [row("a", "m", None, cost_type="UNKNOWN", unknown=3, calls=3)], None,
           {"company_id": "X", "period": "2026-11"})["result"]
    assert r["budget"]["status"] == "NO_BUDGET" and r["totals"]["unknown_cost_calls"] == 3
    assert any("no reported cost" in x for x in r["recommendations"])


def test_bad_period_rejected():
    assert js("buildFinopsReport", [], None, {"company_id": "X", "period": "2026-13"})["ok"] is False
