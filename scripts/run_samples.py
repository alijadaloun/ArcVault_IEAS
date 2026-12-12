"""Send fixtures through the LIVE WF-01 webhook, validate, score, and export actual results.

Usage: .venv\\Scripts\\python scripts/run_samples.py [--set original|additional|all]
Outputs: outputs/original_sample_results.json, outputs/additional_test_results.json,
         outputs/evaluation_results.json
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import pymysql
import requests

sys.path.insert(0, str(Path(__file__).parent))
from arcvault_common import ENV, ROOT, load_json  # noqa: E402

RUN_TAG = __import__('os').environ.get('RUN_TAG', 'v2')
URL = ENV.get("N8N_BASE_URL", "http://localhost:5678") + "/webhook/arcvault/triage"
HDR = {"X-ArcVault-Token": ENV["WEBHOOK_AUTH_TOKEN"]}


def post(body):
    t0 = time.perf_counter()
    r = requests.post(URL, headers=HDR, json=body, timeout=300)
    return r.status_code, r.json(), int((time.perf_counter() - t0) * 1000)


def checks(rec, exp):
    c, s = rec["classification"], {}
    rid = set(rec["escalation"]["rule_ids"])
    if "category" in exp: s["category"] = c["category"] == exp["category"]
    if "priority" in exp: s["priority"] = c["priority"] == exp["priority"]
    if "recommended_queue" in exp: s["recommended_queue"] = rec["routing"]["recommended_queue"] == exp["recommended_queue"]
    if "destination_queue" in exp: s["destination_queue"] = rec["routing"]["destination_queue"] == exp["destination_queue"]
    if "escalation_required" in exp: s["escalation"] = rec["escalation"]["required"] == exp["escalation_required"]
    if "escalation_rule_ids_include" in exp: s["rules_include"] = set(exp["escalation_rule_ids_include"]) <= rid
    if "escalation_rule_ids_exclude" in exp: s["rules_exclude"] = not set(exp["escalation_rule_ids_exclude"]) & rid
    if "escalation_rule_ids_any_of" in exp: s["rules_any"] = bool(set(exp["escalation_rule_ids_any_of"]) & rid)
    disc = exp.get("billing_discrepancy_usd", (exp.get("computed_metrics") or {}).get("billing_discrepancy_usd"))
    if disc is not None: s["discrepancy"] = rec["computed_metrics"]["billing_discrepancy_usd"] == disc
    for k, v in (exp.get("key_entities") or {}).items():
        got = rec["enrichment"]["entities"].get(k)
        if isinstance(v, list):
            s[f"entity:{k}"] = all(any(x.lower() in str(g).lower() for g in got or []) for x in v)
        else:
            s[f"entity:{k}"] = (str(got).lower() == str(v).lower()) if v is not None else got is None
    return s


def run_set(name, fixture_path, schema):
    out = []
    for case in load_json(fixture_path)["requests"]:
        status, body, ms = post({"source": case["source"], "message": case["message"],
                                 "source_event_id": f"{name}-{RUN_TAG}-{case['request_id']}"})
        rec = body if status == 200 and "schema_version" in body else None
        schema_ok, schema_err = False, None
        if rec:
            try:
                jsonschema.validate(rec, schema); schema_ok = True
            except jsonschema.ValidationError as e:
                schema_err = e.message[:200]
        ck = checks(rec, case.get("expected") or {}) if rec else {}
        out.append({"fixture_id": case["request_id"], "scenario": case.get("scenario"), "http_status": status,
                    "client_latency_ms": ms, "schema_valid": schema_ok, "schema_error": schema_err,
                    "checks": ck, "record": rec if rec else body})
        c = rec["classification"] if rec else {}
        print(f"{case['request_id']:<8} {status} {str(c.get('category')):<18} {str(c.get('priority')):<6} "
              f"conf={c.get('confidence_score')} -> {rec['routing']['destination_queue'] if rec else '-':<17} "
              f"{rec['escalation']['rule_ids'] if rec else ''} schema={'ok' if schema_ok else schema_err} "
              f"{'FAIL:' + ','.join(k for k, v in ck.items() if not v) if not all(ck.values()) else ''}", flush=True)
        time.sleep(3)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["original", "additional", "all"], default="all")
    a = ap.parse_args()
    schema = load_json("schemas/support_ticket.schema.json")
    results = {}
    if a.set in ("original", "all"):
        results["original"] = run_set("sample", "data/original_sample_requests.json", schema)
        (ROOT / "outputs/original_sample_results.json").write_text(json.dumps(
            [r["record"] for r in results["original"]], indent=2, ensure_ascii=False), encoding="utf-8")
    if a.set in ("additional", "all"):
        results["additional"] = run_set("ext", "data/additional_test_requests.json", schema)
        (ROOT / "outputs/additional_test_results.json").write_text(json.dumps(
            results["additional"], indent=2, ensure_ascii=False), encoding="utf-8")

    # Reliability checks against the live system
    dup_status, dup_body, _ = post({"source": "Web Form", "message": load_json("data/original_sample_requests.json")["requests"][1]["message"],
                                    "source_event_id": "sample-REQ-002"})
    bad_status, _, _ = post({"source": "Fax", "message": ""})
    noauth = requests.post(URL, json={"source": "Email", "message": "x"}, timeout=60).status_code
    db = pymysql.connect(host=ENV["MYSQL_HOST_LOCAL"], port=int(ENV["MYSQL_PORT"]), user=ENV["MYSQL_USER"],
                         password=ENV["MYSQL_PASSWORD"], database=ENV["MYSQL_DATABASE"])
    with db.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM queue_dispatches d JOIN review_queue r ON r.request_id = d.request_id")
        both = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) - COUNT(DISTINCT request_id, queue) FROM queue_dispatches")
        dup_dispatch = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*), SUM(status='SUCCESS'), SUM(total_tokens), SUM(cost_usd) FROM llm_calls")
        calls = cur.fetchone()
    db.close()

    def agg(rows):
        n = len(rows); ck = [r["checks"] for r in rows]
        keys = sorted({k for c in ck for k in c})
        return {"cases": n, "http_200": sum(r["http_status"] == 200 for r in rows),
                "schema_valid": sum(r["schema_valid"] for r in rows),
                "all_checks_passed": sum(bool(c) and all(c.values()) for c in ck),
                "per_check": {k: f"{sum(c.get(k, False) for c in ck if k in c)}/{sum(k in c for c in ck)}" for k in keys},
                "avg_client_latency_ms": int(sum(r["client_latency_ms"] for r in rows) / n) if n else None}

    ev = {"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": ENV.get("OPENROUTER_TRIAGE_MODEL"),
          "sets": {k: agg(v) for k, v in results.items()},
          "reliability": {"duplicate_resubmission": {"http_status": dup_status, "duplicate_flag": dup_body.get("duplicate") is True},
                          "invalid_input_http_status": bad_status, "missing_token_http_status": noauth,
                          "requests_in_both_standard_and_review_queue": both, "duplicate_dispatch_rows": dup_dispatch},
          "llm_calls_logged": {"total": calls[0], "success": int(calls[1] or 0), "total_tokens": int(calls[2] or 0),
                               "cost_usd": float(calls[3]) if calls[3] is not None else None}}
    (ROOT / "outputs/evaluation_results.json").write_text(json.dumps(ev, indent=2), encoding="utf-8")
    print(json.dumps(ev, indent=1))


if __name__ == "__main__":
    main()
