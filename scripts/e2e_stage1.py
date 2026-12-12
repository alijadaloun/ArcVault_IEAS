"""Stage 1 live checks (uses mocked LLM responses => no API calls). Requires a build with ALLOW_TEST_MOCKS=true.
Writes outputs/stage1_results.json."""
import concurrent.futures as cf
import hashlib
import json
import sys
import uuid
from pathlib import Path

import pymysql
import requests

sys.path.insert(0, str(Path(__file__).parent)); sys.path.insert(0, str(Path(__file__).parent.parent / "tests"))
from arcvault_common import ENV, ROOT  # noqa: E402
from conftest import BASE_LLM  # noqa: E402

BASE = "http://localhost:5678/webhook/arcvault"
H = {"X-ArcVault-Token": ENV["WEBHOOK_AUTH_TOKEN"]}
RUN = uuid.uuid4().hex[:6]
db = pymysql.connect(host=ENV["MYSQL_HOST_LOCAL"], user=ENV["MYSQL_USER"], password=ENV["MYSQL_PASSWORD"],
                     database=ENV["MYSQL_DATABASE"], autocommit=True, cursorclass=pymysql.cursors.DictCursor)


def q(sql, *a):
    with db.cursor() as c:
        c.execute(sql, a); return c.fetchall()


def triage(event, message, mock):
    return requests.post(f"{BASE}/triage", headers=H, json={"source": "Web Form", "message": message, "source_event_id": event,
                                                            "test_llm_response": json.dumps(mock)}, timeout=180)


res = {}
# 1. Concurrent duplicates: 5 identical requests at once -> 1 ticket, 1 dispatch, identical answers
ev, msg = f"conc-{RUN}", f"Concurrent duplicate test {RUN}: report page shows a blank chart."
mock = dict(BASE_LLM, category="Bug Report", priority="Medium", confidence_score=0.9)
with cf.ThreadPoolExecutor(5) as ex:
    rs = list(ex.map(lambda _: triage(ev, msg, mock), range(5)))
rid = next(r.json().get("request_id") or r.json()["record"]["request_id"] for r in rs if r.ok)
res["concurrent_duplicates"] = {
    "http": [r.status_code for r in rs],
    "tickets": q("SELECT COUNT(*) n FROM support_tickets WHERE request_id=%s", rid)[0]["n"],
    "dispatches": q("SELECT COUNT(*) n FROM queue_dispatches WHERE request_id=%s", rid)[0]["n"],
    "reviews": q("SELECT COUNT(*) n FROM review_queue WHERE request_id=%s", rid)[0]["n"],
}

# 2. Recovery: ticket saved but never routed (simulates a crash after Save Ticket) -> resubmit routes it, no LLM call
ev2, msg2 = f"recover-{RUN}", f"Recovery test {RUN}: invoice #5555 is $2,000 but contract is $1,000."
key = hashlib.sha256("|".join(["ARCVAULT", "Web Form", "evt:" + ev2]).encode()).hexdigest()
rid2 = "REQ-" + key[:12].upper()
record = {"schema_version": "1.0", "request_id": rid2, "company_id": "ARCVAULT", "source": "Web Form",
          "received_at": "2026-12-12T00:00:00.000Z", "original_message": msg2,
          "classification": {"category": "Billing Issue", "priority": "Medium", "confidence_score": 0.95},
          "routing": {"recommended_queue": "BILLING", "destination_queue": "HUMAN_REVIEW", "policy_version": "1.0"},
          "escalation": {"required": True, "rule_ids": ["ESC-003"], "reasons": ["ESC-003: $1000 > $500"], "review_status": "PENDING"},
          "summary": "Simulated stored ticket.", "processing_status": "ESCALATED"}
q("INSERT INTO inbound_requests (request_id, company_id, source, source_event_id, idempotency_key, correlation_id, message, "
  "message_sha256, received_at) VALUES (%s,'ARCVAULT','Web Form',%s,%s,%s,%s,%s,UTC_TIMESTAMP(3))",
  rid2, ev2, key, str(uuid.uuid4()), msg2, hashlib.sha256(msg2.encode()).hexdigest())
q("INSERT INTO support_tickets (request_id, company_id, schema_version, category, priority, confidence_score, recommended_queue, "
  "destination_queue, escalation_required, escalation_rule_ids, policy_version, prompt_version, processing_status, record) "
  "VALUES (%s,'ARCVAULT','1.0','Billing Issue','Medium',0.95,'BILLING','HUMAN_REVIEW',1,'[\"ESC-003\"]','1.0','1.0','ESCALATED',%s)",
  rid2, json.dumps(record))
calls_before = q("SELECT COUNT(*) n FROM llm_calls WHERE request_id=%s", rid2)[0]["n"]
r = requests.post(f"{BASE}/triage", headers=H, json={"source": "Web Form", "message": msg2, "source_event_id": ev2}, timeout=180)
res["recovery_saved_not_routed"] = {
    "http": r.status_code, "returned_stored_record": r.ok and r.json().get("summary") == "Simulated stored ticket.",
    "review_rows": q("SELECT COUNT(*) n FROM review_queue WHERE request_id=%s", rid2)[0]["n"],
    "new_llm_calls": q("SELECT COUNT(*) n FROM llm_calls WHERE request_id=%s", rid2)[0]["n"] - calls_before,
    "second_resubmit_is_duplicate": requests.post(f"{BASE}/triage", headers=H, json={"source": "Web Form", "message": msg2,
                                                  "source_event_id": ev2}, timeout=180).json().get("duplicate") is True,
}

# 3. Reviewer decisions via the authenticated WF-06 webhook
rv = q("SELECT review_id, origin_workflow, severity, assigned_team FROM review_queue WHERE request_id=%s", rid2)[0]
dec = lambda tok, body: requests.post(f"{BASE}/review/decision", headers={"X-ArcVault-Token": tok}, json=body, timeout=60)
ok = dec(ENV["TOKEN_REVIEWER"], {"review_id": rv["review_id"], "decision": "APPROVED", "notes": "Refund approved, credit $1,000."})
res["review_decision"] = {
    "review_row": rv, "valid_decision": [ok.status_code, ok.json()],
    "second_decision_same_item": dec(ENV["TOKEN_REVIEWER"], {"review_id": rv["review_id"], "decision": "REJECTED"}).status_code,
    "wrong_token": dec("not-a-token", {"review_id": rv["review_id"], "decision": "APPROVED"}).status_code,
    "non_reviewer_token": dec(ENV["TOKEN_ARCVAULT_FINANCE"], {"review_id": rv["review_id"], "decision": "APPROVED"}).status_code,
    "bad_body": dec(ENV["TOKEN_REVIEWER"], {"review_id": "x", "decision": "MAYBE"}).status_code,
    "stored": q("SELECT review_status, final_decision, reviewer_id, reviewer_notes, reviewed_at IS NOT NULL decided "
                "FROM review_queue WHERE review_id=%s", rv["review_id"])[0],
}
res["llm_calls_mock_rows_logged"] = q("SELECT COUNT(*) n FROM llm_calls WHERE workflow_name LIKE '%%(mock)'")[0]["n"]
(ROOT / "outputs/stage1_results.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
print(json.dumps(res, indent=1, default=str))
