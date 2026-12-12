"""Compare FREE OpenRouter models on the triage task, using the exact prompt,
schema and policy engine used by WF-01. Live calls; results are real.

Usage:
    .venv\\Scripts\\python scripts/evaluate_models.py MODEL [MODEL ...] [--set original|all] [--delay 4]
Writes outputs/model_comparison.json (appends a run).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone

import jsonschema

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from arcvault_common import ROOT, load_json, policy_engine, seed_policy, triage_call  # noqa: E402


def parse_content(content: str | None):
    if not content:
        return None, ["empty content"]
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
    try:
        return json.loads(text), []
    except json.JSONDecodeError as exc:
        return None, [f"invalid JSON: {exc.msg}"]


def run_case(model, case, schema):
    attempts, errors, prev, parsed, calls = 0, [], None, None, []
    while attempts < 2:
        attempts += 1
        res = triage_call(model, case["source"], case["message"], retry_errors=errors or None, previous=prev)
        calls.append({k: res[k] for k in ("http_status", "latency_ms", "model_returned", "usage", "error")})
        if res["error"]:
            errors = [res["error"]]
            if res["http_status"] in (400, 401, 402, 403, 404):
                break  # permanent — do not retry
            time.sleep(5)
            continue
        parsed, errors = parse_content(res["content"])
        if parsed is not None:
            errors = policy_engine({"op": "validate", "output": parsed})["errors"]
            if not errors:
                try:
                    jsonschema.validate(parsed, schema)
                except jsonschema.ValidationError as exc:
                    errors = [f"schema: {exc.message[:150]}"]
        if not errors:
            break
        prev, parsed = res["content"], None
    decided = policy_engine({"op": "apply", "llm": parsed, "policy": seed_policy(),
                             "ctx": {"message": case["message"], "llm_errors": errors}})
    return {"request_id": case["request_id"], "attempts": attempts, "valid": parsed is not None,
            "errors": errors, "llm": parsed, "decided": decided, "calls": calls}


def score(result, expected):
    d, s = result["decided"], {}
    c = d["classification"]
    if "category" in expected: s["category"] = c["category"] == expected["category"]
    if "priority" in expected: s["priority"] = c["priority"] == expected["priority"]
    if "destination_queue" in expected: s["destination"] = d["routing"]["destination_queue"] == expected["destination_queue"]
    if "escalation_required" in expected: s["escalation"] = d["escalation"]["required"] == expected["escalation_required"]
    rid = set(d["escalation"]["rule_ids"])
    if "escalation_rule_ids_include" in expected: s["rules_include"] = set(expected["escalation_rule_ids_include"]) <= rid
    if "escalation_rule_ids_exclude" in expected: s["rules_exclude"] = not (set(expected["escalation_rule_ids_exclude"]) & rid)
    if "escalation_rule_ids_any_of" in expected: s["rules_any"] = bool(set(expected["escalation_rule_ids_any_of"]) & rid)
    disc = expected.get("billing_discrepancy_usd", (expected.get("computed_metrics") or {}).get("billing_discrepancy_usd"))
    if disc is not None: s["discrepancy"] = d["computed_metrics"]["billing_discrepancy_usd"] == disc
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="+")
    ap.add_argument("--set", choices=["original", "all"], default="all")
    ap.add_argument("--delay", type=float, default=4.0, help="seconds between cases (free-tier rate limits)")
    args = ap.parse_args()
    schema = load_json("schemas/support_triage_llm_output.schema.json")
    cases = [dict(c, set="original") for c in load_json("data/original_sample_requests.json")["requests"]]
    if args.set == "all":
        cases += [dict(c, set="additional") for c in load_json("data/additional_test_requests.json")["requests"]]

    run = {"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "models": {}}
    for model in args.models:
        rows = []
        for case in cases:
            r = run_case(model, case, schema)
            r["set"] = case["set"]
            r["checks"] = score(r, case.get("expected") or {})
            rows.append(r)
            c = r["decided"]["classification"]
            fails = [k for k, v in r["checks"].items() if not v]
            print(f"{model[:34]:<34} {case['request_id']:<8} valid={r['valid']!s:<5} "
                  f"{str(c['category']):<18} {str(c['priority']):<6} conf={c['confidence_score']} "
                  f"-> {r['decided']['routing']['destination_queue']:<17} {r['decided']['escalation']['rule_ids']} "
                  f"{'FAIL:' + ','.join(fails) if fails else ''}", flush=True)
            time.sleep(args.delay)
        orig = [r for r in rows if r["set"] == "original"]
        lat = [c["latency_ms"] for r in rows for c in r["calls"] if not c["error"]]
        summary = {
            "original_category": f"{sum(r['checks'].get('category', False) for r in orig)}/{len(orig)}",
            "original_priority": f"{sum(r['checks'].get('priority', False) for r in orig)}/{len(orig)}",
            "original_routing": f"{sum(r['checks'].get('destination', False) for r in orig)}/{len(orig)}",
            "all_checks_passed": f"{sum(all(r['checks'].values()) for r in rows)}/{len(rows)}",
            "valid_json": f"{sum(r['valid'] for r in rows)}/{len(rows)}",
            "retries": sum(r["attempts"] - 1 for r in rows),
            "avg_latency_ms": int(sum(lat) / len(lat)) if lat else None,
            "models_returned": sorted({c["model_returned"] for r in rows for c in r["calls"] if c["model_returned"]}),
        }
        print(f"SUMMARY {model}: {json.dumps(summary)}", flush=True)
        run["models"][model] = {"summary": summary, "results": rows}

    out = ROOT / "outputs" / "model_comparison.json"
    history = json.loads(out.read_text(encoding="utf-8")) if out.exists() else []
    history.append(run)
    out.write_text(json.dumps(history, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
