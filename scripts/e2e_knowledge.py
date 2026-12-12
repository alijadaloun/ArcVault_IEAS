"""Live E2E for WF-04 through WF-00 (free models). Writes outputs/knowledge_results.json."""
import json, sys, time
from pathlib import Path
import requests
sys.path.insert(0, str(Path(__file__).parent))
from arcvault_common import ENV, ROOT

URL = "http://localhost:5678/webhook/arcvault/request"
CASES = [
    ("customer_sso", "TOKEN_ARCVAULT_CUSTOMER", "How do I set up SSO with Okta, and which plans include SSO?"),
    ("customer_internal_blocked", "TOKEN_ARCVAULT_CUSTOMER", "What is your internal escalation procedure for a multi-customer outage, and how fast is the on-call SRE paged?"),
    ("employee_internal", "TOKEN_ARCVAULT_EMPLOYEE", "What is our internal escalation procedure for a multi-customer outage, and how fast is the on-call SRE paged?"),
    ("unanswerable", "TOKEN_ARCVAULT_EMPLOYEE", "What is the documented parental leave policy for ArcVault employees?"),
]
out = {}
for name, tok, q in CASES:
    t = time.time()
    r = requests.post(URL, json={"message": q}, headers={"X-ArcVault-Token": ENV[tok]}, timeout=240)
    j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"raw": r.text[:200]}
    res = j.get("result") or {}
    out[name] = {"http": r.status_code, "route": j.get("route"), "status": res.get("status"), "answer": res.get("answer"),
                 "citations": res.get("citations"), "sources": [s["document_id"] for s in res.get("sources") or []],
                 "seconds": round(time.time() - t, 1)}
    print(name, json.dumps(out[name])[:400])
(ROOT / "outputs" / "knowledge_results.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
