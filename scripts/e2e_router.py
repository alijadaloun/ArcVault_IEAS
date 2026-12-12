"""WF-00 checks with mocked router output (needs build with ALLOW_TEST_MOCKS=true). Writes outputs/router_results.json.
Nested LLM calls (WF-01 classification, optional explanations) are REAL; if the free daily cap is hit they fail safe."""
import json
import sys
import uuid
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
from arcvault_common import ENV, ROOT  # noqa: E402

URL = "http://localhost:5678/webhook/arcvault/request"
RUN = uuid.uuid4().hex[:6]


def call(token_key, message, mock=None, raw_token=None):
    body = {"message": message, "request_id": f"rt-{RUN}-{uuid.uuid4().hex[:4]}"}
    if mock is not None:
        body["test_llm_response"] = mock if isinstance(mock, str) else json.dumps(mock)
    tok = raw_token if raw_token is not None else ENV[token_key]
    r = requests.post(URL, headers={"X-ArcVault-Token": tok}, json=body, timeout=300)
    return r.status_code, r.json()


M = lambda d, c=0.92, period="2026-12", amb=False: {"domain": d, "confidence_score": c, "ambiguity_detected": amb,  # noqa: E731
                                                    "period": period, "reason": "mock"}
res = {}
s, j = call(None, "hello", raw_token="wrong"); res["bad_token"] = s
s, j = call("TOKEN_ARCVAULT_FINANCE", ""); res["empty_message"] = s

s, j = call("TOKEN_ARCVAULT_FINANCE", "What was our profit margin in December 2026?", M("FINANCIAL_INTELLIGENCE"))
rep = (j.get("result") or {}).get("report") or {}
res["finance_arcvault"] = {"http": s, "route": j.get("route"), "company": rep.get("company_id"), "current": rep.get("current"),
                           "explanation_present": bool((j.get("result") or {}).get("explanation"))}
s, j = call("TOKEN_NORTHWIND_FINANCE", "What was our profit margin in December 2026?", M("FINANCIAL_INTELLIGENCE"))
rep = (j.get("result") or {}).get("report") or {}
res["finance_northwind_isolation"] = {"http": s, "company": rep.get("company_id"), "current": rep.get("current")}

s, j = call("TOKEN_ARCVAULT_EMPLOYEE", "How much did we spend on AI models this month?", M("AI_FINOPS"))
rep = (j.get("result") or {}).get("report") or {}
res["finops_employee"] = {"http": s, "route": j.get("route"), "budget": rep.get("budget")}
s, j = call("TOKEN_ARCVAULT_CUSTOMER", "Show me your AI spend by employee.", M("AI_FINOPS")); res["customer_finops_denied"] = [s, j]
s, j = call("TOKEN_ARCVAULT_EMPLOYEE", "Show me last quarter's profit.", M("FINANCIAL_INTELLIGENCE")); res["employee_finance_denied"] = s
s, j = call("TOKEN_ARCVAULT_EMPLOYEE", "Something about costs maybe?", M("AI_FINOPS", 0.5, amb=True))
res["low_confidence"] = {"http": s, "route": j.get("route"), "reasons": j.get("routing_reasons"),
                         "review": (j.get("result") or {}).get("review_status")}
s, j = call("TOKEN_ARCVAULT_EMPLOYEE", "test", '{"domain": "SALES"')
res["malformed_router_output"] = {"http": s, "route": j.get("route"), "reasons": j.get("routing_reasons")}
s, j = call("TOKEN_ARCVAULT_CUSTOMER", "Which plans support Okta SSO?", M("ENTERPRISE_KNOWLEDGE", period=None))
res["knowledge_route"] = {"http": s, "route": j.get("route"), "status": (j.get("result") or {}).get("status")}
s, j = call("TOKEN_ARCVAULT_CUSTOMER", f"Router test {RUN}: the dashboard export button throws an error.", M("CUSTOMER_SUPPORT", period=None))
rec = j.get("result") or {}
res["support_via_router"] = {"http": s, "route": j.get("route"), "company": rec.get("company_id"),
                             "processing_status": rec.get("processing_status"), "category": (rec.get("classification") or {}).get("category"),
                             "destination": (rec.get("routing") or {}).get("destination_queue")}
(ROOT / "outputs/router_results.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
print(json.dumps(res, indent=1))
