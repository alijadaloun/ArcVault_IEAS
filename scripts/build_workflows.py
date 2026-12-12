"""Generate importable n8n workflow JSON for WF-01 (triage) and WF-06 (human review).

Prompt text and policy-engine code are embedded verbatim from prompts/ and
workflows/src/, so the workflow, the docs and the unit tests share one source.
No secrets are written: nodes reference credentials by id/name only.

Usage: .venv\\Scripts\\python scripts/build_workflows.py
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from arcvault_common import ENV, ROOT, load_json, prompt_block, provider_schema  # noqa: E402

WF01_ID, WF06_ID = "ArcVaultWF01Tria", "ArcVaultWF06Revw"
CRED_MYSQL = {"mySql": {"id": "ArcVaultMySQL001", "name": "ArcVault MySQL (app)"}}
CRED_HOOK = {"httpHeaderAuth": {"id": "ArcVaultHookAuth", "name": "ArcVault Webhook Token"}}
CRED_OR = {"httpHeaderAuth": {"id": "ArcVaultORouter1", "name": "OpenRouter API"}}
PROMPT_VERSION = "1.0"
ENGINE = (ROOT / "workflows" / "src" / "policy_engine.js").read_text(encoding="utf-8")


def nid(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"arcvault/{name}"))


def node(name, type_, version, pos, params, **extra):
    n = {"id": nid(name), "name": name, "type": type_, "typeVersion": version, "position": pos, "parameters": params}
    n.update(extra)
    return n


def code(name, pos, js, **extra):
    return node(name, "n8n-nodes-base.code", 2, pos, {"jsCode": js}, **extra)


def mysql_insert(name, pos, table, skip_conflict=True):
    return node(name, "n8n-nodes-base.mySql", 2.4, pos, {
        "table": {"__rl": True, "mode": "name", "value": table},
        "dataMode": "autoMapInputData",
        "options": {"skipOnConflict": skip_conflict},
    }, credentials=CRED_MYSQL)


def mysql_query(name, pos, query, replacements, **extra):
    return node(name, "n8n-nodes-base.mySql", 2.4, pos, {
        "operation": "executeQuery", "query": query, "options": {"queryReplacement": replacements},
    }, credentials=CRED_MYSQL, retryOnFail=True, maxTries=3, waitBetweenTries=2000, **extra)


def if_node(name, pos, left_expr):
    return node(name, "n8n-nodes-base.if", 2.2, pos, {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
            "conditions": [{"id": nid(name + "c"), "leftValue": left_expr, "rightValue": "",
                            "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
            "combinator": "and",
        },
        "options": {},
    })


def respond(name, pos, body_expr, status=200):
    return node(name, "n8n-nodes-base.respondToWebhook", 1.1, pos, {
        "respondWith": "json", "responseBody": body_expr,
        "options": {"responseCode": status, "responseHeaders": {"entries": [{"name": "X-Correlation-Id",
                    "value": "={{ $('Validate Request').first().json.request?.correlation_id ?? '' }}"}]}},
    })


def sticky(name, pos, text, w=360, h=160, color=7):
    return node(name, "n8n-nodes-base.stickyNote", 1, pos, {"content": text, "width": w, "height": h, "color": color})


def connect(pairs):
    conns: dict = {}
    for src, dst, *idx in pairs:
        out = idx[0] if idx else 0
        conns.setdefault(src, {"main": []})
        while len(conns[src]["main"]) <= out:
            conns[src]["main"].append([])
        conns[src]["main"][out].append({"node": dst, "type": "main", "index": 0})
    return conns


# ----------------------------------------------------------------- shared helpers
LLM_ID = "ArcVaultLLMCall1"
ALLOW_TEST_MOCKS = __import__("os").environ.get("ALLOW_TEST_MOCKS", ENV.get("ALLOW_TEST_MOCKS", "false")).lower() == "true"


def mysql_write(name, pos, table, columns: dict):
    """MySQL INSERT with explicit column -> expression mapping (parameterized by n8n). Skips on duplicate key."""
    return node(name, "n8n-nodes-base.mySql", 2.4, pos, {
        "table": {"__rl": True, "mode": "name", "value": table},
        "dataMode": "defineBelow",
        "valuesToSend": {"values": [{"column": c, "value": v} for c, v in columns.items()]},
        "options": {"skipOnConflict": True},
    }, credentials=CRED_MYSQL, retryOnFail=True, maxTries=3, waitBetweenTries=2000)


def sub_trigger(name, pos, fields):
    return node(name, "n8n-nodes-base.executeWorkflowTrigger", 1.1, pos, {
        "inputSource": "workflowInputs", "workflowInputs": {"values": [{"name": f, "type": "any"} for f in fields]}})


def call_wf(name, pos, wf_id, inputs: dict, **extra):
    """Execute Workflow with explicit named inputs (no shaping nodes needed)."""
    return node(name, "n8n-nodes-base.executeWorkflow", 1.2, pos, {
        "source": "database", "workflowId": {"__rl": True, "mode": "id", "value": wf_id}, "mode": "once",
        "workflowInputs": {"mappingMode": "defineBelow", "value": inputs, "matchingColumns": [],
                           "schema": [{"id": k, "displayName": k, "required": False, "defaultMatch": False, "display": True,
                                       "canBeUsedToMatch": True, "type": "any", "removed": False} for k in inputs],
                           "attemptToConvertTypes": False, "convertFieldsToString": False},
        "options": {"waitForSubWorkflow": True}}, **extra)


def switch(name, pos, rules: list[tuple[str, str]], fallback: str):
    """rules: [(output_name, boolean expression)], plus a named fallback output (last)."""
    return node(name, "n8n-nodes-base.switch", 3.2, pos, {
        "rules": {"values": [{
            "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                           "conditions": [{"id": nid(name + out), "leftValue": expr, "rightValue": "",
                                           "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                           "combinator": "and"},
            "renameOutput": True, "outputKey": out} for out, expr in rules]},
        "options": {"fallbackOutput": "extra", "renameFallbackOutput": fallback}})


def llm_inputs(body_expr, company_expr, request_expr, workflow, stage, prompt_version, mock_expr="''"):
    return {"llm_body": f"={{{{ {body_expr} }}}}", "company_id": f"={{{{ {company_expr} }}}}",
            "request_id": f"={{{{ {request_expr} }}}}", "workflow_name": workflow, "stage": stage,
            "prompt_version": prompt_version, "started_at_ms": "={{ Date.now() }}", "mock_content": f"={{{{ {mock_expr} }}}}"}


# ----------------------------------------------------------------- Shared: LLM Call
LLM_INTERPRET_JS = r"""// One place that understands OpenRouter responses and builds the usage log row.
const inp = $('When Called by Workflow').first().json;
const mocked = typeof inp.mock_content === 'string' && inp.mock_content.length > 0;
let ok = false, content = null, error = null, body = null, code = null;
if (mocked) { ok = true; content = inp.mock_content; }
else {
  const res = $('Call OpenRouter').first().json || {};
  code = res.statusCode || null;
  body = res.body;
  if (typeof body === 'string') { try { body = JSON.parse(body); } catch (e) { body = null; } }
  if (res.error || !body || !Array.isArray(body.choices)) {
    error = 'HTTP ' + (code || 'n/a') + ': ' + String((res.error && (res.error.message || res.error)) || (body && body.error && body.error.message) || 'no response').slice(0, 150);
  } else {
    content = body.choices[0] && body.choices[0].message ? body.choices[0].message.content : null;
    ok = !!content; if (!ok) error = 'empty content';
  }
}
const usage = (body && body.usage) || {};
const cost = typeof usage.cost === 'number' ? usage.cost : null;
const latency = inp.started_at_ms ? Date.now() - Number(inp.started_at_ms) : null;
const status = ok ? 'SUCCESS' : /429/.test(error || '') ? 'RATE_LIMITED' : /timeout|ETIMEDOUT/i.test(error || '') ? 'TIMEOUT' : 'PROVIDER_ERROR';
const modelReturned = mocked ? 'mock' : (body && body.model) || null;
return [{ json: {
  ok, content, error, model_returned: modelReturned,
  input_tokens: usage.prompt_tokens ?? null, output_tokens: usage.completion_tokens ?? null, cost_usd: cost, latency_ms: latency,
  log_row: {
    request_id: inp.request_id || null, company_id: inp.company_id, workflow_name: inp.workflow_name + (mocked ? ' (mock)' : ''),
    execution_id: String($execution.id), stage: inp.stage, generation_id: (body && body.id) || null,
    model_requested: (inp.llm_body && inp.llm_body.model) || 'unknown', model_returned: modelReturned,
    prompt_version: inp.prompt_version || 'n/a', input_tokens: usage.prompt_tokens ?? null, output_tokens: usage.completion_tokens ?? null,
    total_tokens: usage.total_tokens ?? null, cost_usd: cost, cost_source: cost !== null ? 'PROVIDER_REPORTED' : 'UNAVAILABLE',
    cost_type: cost !== null ? 'ACTUAL' : 'UNKNOWN', latency_ms: latency, status,
    error_class: ok ? null : (code ? 'HTTP_' + code : 'NETWORK'), data_origin: mocked ? 'SYNTHETIC' : 'LIVE',
  },
} }];
"""


def build_llm_call() -> dict:
    L = "$('Interpret Response').first().json.log_row"
    nodes = [
        sticky("Overview", [0, -300], "## Shared — LLM Call\nEvery LLM request in ArcVault goes through here: one OpenRouter call (free model, retry ×2) and **one usage row in `llm_calls`** per call, success or failure.\n`mock_content` skips the API (development/tests only).", 520, 180, 4),
        sub_trigger("When Called by Workflow", [0, 0], ["llm_body", "company_id", "request_id", "workflow_name", "stage",
                                                        "prompt_version", "started_at_ms", "mock_content"]),
        if_node("Use Mock?", [240, 0], "={{ typeof $json.mock_content === 'string' && $json.mock_content.length > 0 }}"),
        node("Call OpenRouter", "n8n-nodes-base.httpRequest", 4.2, [480, 120], {
            "method": "POST", "url": f"{ENV.get('OPENROUTER_BASE_URL', 'https://openrouter.ai/api/v1')}/chat/completions",
            "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
            "sendBody": True, "specifyBody": "json", "jsonBody": "={{ JSON.stringify($json.llm_body) }}",
            "options": {"timeout": 90000, "response": {"response": {"fullResponse": True}}},
        }, credentials=CRED_OR, retryOnFail=True, maxTries=2, waitBetweenTries=4000, onError="continueRegularOutput"),
        code("Interpret Response", [720, 0], LLM_INTERPRET_JS),
        mysql_write("Log LLM Call", [960, 0], "llm_calls", {k: f"={{{{ {L}.{k} }}}}" for k in [
            "request_id", "company_id", "workflow_name", "execution_id", "stage", "generation_id", "model_requested",
            "model_returned", "prompt_version", "input_tokens", "output_tokens", "total_tokens", "cost_usd", "cost_source",
            "cost_type", "latency_ms", "status", "error_class", "data_origin"]}),
        code("Return Result", [1200, 0], "const r = Object.assign({}, $('Interpret Response').first().json);\ndelete r.log_row;\nreturn [{ json: r }];\n"),
    ]
    conns = connect([("When Called by Workflow", "Use Mock?"), ("Use Mock?", "Interpret Response", 0),
                     ("Use Mock?", "Call OpenRouter", 1), ("Call OpenRouter", "Interpret Response"),
                     ("Interpret Response", "Log LLM Call"), ("Log LLM Call", "Return Result")])
    return {"id": LLM_ID, "name": "Shared — LLM Call", "nodes": nodes, "connections": conns, "active": False,
            "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}


# ----------------------------------------------------------------- WF-01 Customer Support Triage
def validate_js(model: str) -> str:
    schema = provider_schema(load_json("schemas/support_triage_llm_output.schema.json"))
    return (
        "// 1. Validate the untrusted request and prepare the LLM request.\n"
        "// company_id: webhook = this channel's credential (ARCVAULT); sub-workflow = authenticated context from WF-00.\n"
        f"const MODEL = {json.dumps(model)};\n"
        f"const PROMPT_VERSION = {json.dumps(PROMPT_VERSION)};\n"
        f"const ALLOW_TEST_MOCKS = {json.dumps(ALLOW_TEST_MOCKS)};  // build-time flag; false in normal builds\n"
        "// Prompt copied verbatim from prompts/customer_triage.md\n"
        f"const SYSTEM_PROMPT = {json.dumps(prompt_block('SYSTEM PROMPT'))};\n"
        f"const USER_TEMPLATE = {json.dumps(prompt_block('USER TEMPLATE'))};\n"
        f"const SCHEMA = {json.dumps(schema)};\n"
        r"""
const crypto = require('crypto');
const SOURCES = ['Email', 'Web Form', 'Support Portal'];
const input = $input.first().json;
const fromWebhook = input.body !== undefined && input.headers !== undefined;
const b = fromWebhook ? input.body : input;
const COMPANY_ID = fromWebhook ? 'ARCVAULT' : input.company_id;
const errors = [];
if (!b || typeof b !== 'object' || Array.isArray(b)) errors.push('body must be a JSON object');
else {
  if (!SOURCES.includes(b.source)) errors.push('source must be one of: ' + SOURCES.join(', '));
  if (typeof b.message !== 'string' || !b.message.trim()) errors.push('message must be a non-empty string');
  else if (b.message.length > 5000) errors.push('message exceeds 5000 characters');
  if (b.source_event_id != null && (typeof b.source_event_id !== 'string' || b.source_event_id.length > 128)) errors.push('source_event_id must be a string up to 128 chars');
  if (!COMPANY_ID) errors.push('company context missing');
}
if (errors.length) return [{ json: { valid: false, errors } }];

const sha = s => crypto.createHash('sha256').update(s, 'utf8').digest('hex');
const message = b.message.trim();
// Duplicate prevention: same upstream event (or same text from the same channel) => same key.
const key = sha([COMPANY_ID, b.source, b.source_event_id ? 'evt:' + b.source_event_id : 'msg:' + sha(message)].join('|'));
const now = new Date();
return [{ json: {
  valid: true,
  request: {
    request_id: 'REQ-' + key.slice(0, 12).toUpperCase(), company_id: COMPANY_ID, source: b.source,
    source_event_id: b.source_event_id || null, idempotency_key: key, correlation_id: crypto.randomUUID(),
    message, message_sha256: sha(message), received_at: now.toISOString(),
    received_at_sql: now.toISOString().replace('T', ' ').replace('Z', ''),
  },
  llm_body: {
    model: MODEL, temperature: 0, max_tokens: 3000, reasoning: { effort: 'low', exclude: true },
    messages: [
      { role: 'system', content: SYSTEM_PROMPT },
      { role: 'user', content: USER_TEMPLATE.replace('{{source}}', b.source).replace('{{message}}', message) },
    ],
    response_format: { type: 'json_schema', json_schema: { name: 'support_triage', strict: true, schema: SCHEMA } },
    provider: { require_parameters: true },
    usage: { include: true },
  },
  prompt_version: PROMPT_VERSION,
  mock_content: (ALLOW_TEST_MOCKS && typeof b.test_llm_response === 'string') ? b.test_llm_response : '',
} }];
""")


APPLY_JS = ENGINE + r"""
// ---- 2. Validate the LLM output, apply deterministic rules, build the final record.
const v = $('Validate Request').first().json;
const req = v.request;
const res = $input.first().json || {};   // result of Shared — LLM Call
let llm = null, errors = [];
if (!res.ok) {
  errors = ['LLM call failed: ' + String(res.error || 'unknown').slice(0, 150)];
} else {
  try {
    llm = JSON.parse(String(res.content || '').trim().replace(/^```(?:json)?\s*|\s*```$/g, ''));
    errors = validateTriageOutput(llm);
  } catch (e) { errors = ['invalid JSON: ' + e.message.slice(0, 100)]; }
  if (errors.length) llm = null;  // never use a partially valid output
}
const d = applyPolicy(llm, DEFAULT_POLICY, { message: req.message, llm_errors: errors });
const record = {
  schema_version: '1.0',
  request_id: req.request_id, company_id: req.company_id, source: req.source, received_at: req.received_at,
  original_message: req.message,
  classification: d.classification, enrichment: d.enrichment, computed_metrics: d.computed_metrics,
  routing: d.routing, escalation: d.escalation, knowledge_references: [], summary: d.summary,
  // Informational copy of this request's usage. FinOps sums ONLY llm_calls (no double counting).
  processing_metadata: {
    model_requested: v.llm_body.model, model_returned: res.model_returned || null,
    prompt_version: v.prompt_version, execution_id: String($execution.id), attempts: 1,
    input_tokens: res.input_tokens ?? null, output_tokens: res.output_tokens ?? null, cost_usd: res.cost_usd ?? null,
    latency_ms: res.latency_ms ?? null, processed_at: new Date().toISOString(), correlation_id: req.correlation_id,
  },
  processing_status: d.processing_status,
};
return [{ json: { record } }];
"""

R = "$('Validate Request').first().json.request"
REC = "$('Load Saved Ticket').first().json.record"


def build_wf01(model: str) -> dict:
    X = lambda i: 240 * i  # noqa: E731
    find_sql = ("SELECT t.record, (EXISTS (SELECT 1 FROM queue_dispatches d WHERE d.request_id = r.request_id) "
                "OR EXISTS (SELECT 1 FROM review_queue q WHERE q.request_id = r.request_id)) AS routed "
                "FROM inbound_requests r LEFT JOIN support_tickets t ON t.request_id = r.request_id "
                "WHERE r.company_id = $1 AND r.idempotency_key = $2")
    nodes = [
        sticky("Overview", [X(0), -340],
               "## WF-01 Customer Support Triage\n"
               "1. **Validate** request · skip finished duplicates · resume saved-but-unrouted tickets\n2. **Save** raw request\n"
               "3. **Classify** via Shared LLM Call (category, priority, confidence, entities, summary)\n"
               "4. **Apply rules** in code: queue + escalation ESC-001…006 (LLM never routes)\n"
               "5. **Save ticket** → reload stored ticket → team queue **or** WF-06 human review → JSON response", 600, 220, 4),
        node("Webhook", "n8n-nodes-base.webhook", 2, [X(0), 0], {
            "httpMethod": "POST", "path": "arcvault/triage", "authentication": "headerAuth",
            "responseMode": "responseNode", "options": {}}, credentials=CRED_HOOK, webhookId=nid("wf01-webhook")),
        sub_trigger("When Called by WF-00", [X(0), 200], ["source", "message", "source_event_id", "company_id"]),
        code("Validate Request", [X(1), 0], validate_js(model)),
        if_node("Valid?", [X(2), 0], "={{ $json.valid }}"),
        respond("Respond Invalid", [X(3), 220], "={{ { error: 'invalid_request', details: $json.errors } }}", 400),
        mysql_query("Find Existing Ticket", [X(3), 0], find_sql,
                    "={{ [$json.request.company_id, $json.request.idempotency_key] }}", alwaysOutputData=True),
        switch("Ticket Status?", [X(4), 0],
               [("Done", "={{ !!$json.record && Number($json.routed) === 1 }}"),
                ("Saved, not routed", "={{ !!$json.record }}")], "New"),
        respond("Respond Duplicate", [X(5), -220],
                "={{ { duplicate: true, record: typeof $json.record === 'string' ? JSON.parse($json.record) : $json.record } }}"),
        mysql_write("Save Request", [X(5), 180], "inbound_requests", {
            "request_id": f"={{{{ {R}.request_id }}}}", "company_id": f"={{{{ {R}.company_id }}}}",
            "source": f"={{{{ {R}.source }}}}", "source_event_id": f"={{{{ {R}.source_event_id }}}}",
            "idempotency_key": f"={{{{ {R}.idempotency_key }}}}", "correlation_id": f"={{{{ {R}.correlation_id }}}}",
            "message": f"={{{{ {R}.message }}}}", "message_sha256": f"={{{{ {R}.message_sha256 }}}}",
            "received_at": f"={{{{ {R}.received_at_sql }}}}", "status": "RECEIVED"}),
        call_wf("Classify with LLM", [X(6), 180], LLM_ID, llm_inputs(
            "$('Validate Request').first().json.llm_body", f"{R}.company_id", f"{R}.request_id",
            "WF-01 Customer Triage", "triage_classification", PROMPT_VERSION, "$('Validate Request').first().json.mock_content")),
        code("Apply Rules & Build Record", [X(7), 180], APPLY_JS),
        mysql_write("Save Ticket", [X(8), 180], "support_tickets", {
            "request_id": "={{ $json.record.request_id }}", "company_id": "={{ $json.record.company_id }}",
            "schema_version": "1.0", "category": "={{ $json.record.classification.category }}",
            "priority": "={{ $json.record.classification.priority }}",
            "confidence_score": "={{ $json.record.classification.confidence_score }}",
            "recommended_queue": "={{ $json.record.routing.recommended_queue }}",
            "destination_queue": "={{ $json.record.routing.destination_queue }}",
            "escalation_required": "={{ $json.record.escalation.required ? 1 : 0 }}",
            "escalation_rule_ids": "={{ JSON.stringify($json.record.escalation.rule_ids) }}",
            "billing_discrepancy_cents": "={{ $json.record.computed_metrics.billing_discrepancy_cents }}",
            "policy_version": "={{ $json.record.routing.policy_version }}",
            "prompt_version": "={{ $json.record.processing_metadata.prompt_version }}",
            "model_requested": "={{ $json.record.processing_metadata.model_requested }}",
            "model_returned": "={{ $json.record.processing_metadata.model_returned }}",
            "processing_status": "={{ $json.record.processing_status }}",
            "record": "={{ JSON.stringify($json.record) }}"}),
        # Always route the STORED ticket: the first writer wins under concurrency, and a
        # saved-but-unrouted ticket (crash between steps) resumes without a new LLM call.
        mysql_query("Load Saved Ticket", [X(9), 0], "SELECT record FROM support_tickets WHERE request_id = $1",
                    f"={{{{ [{R}.request_id] }}}}"),
        if_node("Needs Human Review?", [X(10), 0], "={{ $json.record.escalation.required }}"),
        call_wf("Send to Human Review", [X(11), -120], WF06_ID, {
            "origin_workflow": "WF-01", "company_id": f"={{{{ {REC}.company_id }}}}", "request_id": f"={{{{ {REC}.request_id }}}}",
            "source_ref": "", "severity": f"={{{{ {REC}.classification.priority === 'High' ? 'HIGH' : 'MEDIUM' }}}}",
            "assigned_team": f"={{{{ {REC}.routing.recommended_queue || 'SUPPORT_LEADS' }}}}",
            "reasons": f"={{{{ {REC}.escalation.reasons }}}}", "rule_ids": f"={{{{ {REC}.escalation.rule_ids }}}}",
            "payload": f"={{{{ {REC} }}}}"}),
        mysql_write("Dispatch to Team Queue", [X(11), 120], "queue_dispatches", {
            "request_id": f"={{{{ {REC}.request_id }}}}", "company_id": f"={{{{ {REC}.company_id }}}}",
            "queue": f"={{{{ {REC}.routing.destination_queue }}}}",
            "dispatch_key": f"={{{{ 'DISPATCH:' + {REC}.request_id }}}}",  # one dispatch per request, ever
            "status": "DISPATCHED", "attempts": "1",
            "payload": f"={{{{ JSON.stringify({{ category: {REC}.classification.category, priority: {REC}.classification.priority, summary: {REC}.summary }}) }}}}",
            "dispatched_at": "={{ new Date().toISOString().replace('T', ' ').replace('Z', '') }}"}),
        respond("Send Response", [X(12), 0], f"={{{{ {REC} }}}}"),
        # Sub-workflow callers (WF-00) receive the last node's output: return the stored record.
        code("Return Record", [X(13), 0], "return [{ json: $('Load Saved Ticket').first().json.record }];\n"),
    ]
    conns = connect([
        ("Webhook", "Validate Request"), ("When Called by WF-00", "Validate Request"), ("Validate Request", "Valid?"),
        ("Valid?", "Find Existing Ticket", 0), ("Valid?", "Respond Invalid", 1),
        ("Find Existing Ticket", "Ticket Status?"),
        ("Ticket Status?", "Respond Duplicate", 0), ("Ticket Status?", "Load Saved Ticket", 1), ("Ticket Status?", "Save Request", 2),
        ("Save Request", "Classify with LLM"), ("Classify with LLM", "Apply Rules & Build Record"),
        ("Apply Rules & Build Record", "Save Ticket"), ("Save Ticket", "Load Saved Ticket"),
        ("Load Saved Ticket", "Needs Human Review?"),
        ("Needs Human Review?", "Send to Human Review", 0), ("Needs Human Review?", "Dispatch to Team Queue", 1),
        ("Send to Human Review", "Send Response"), ("Dispatch to Team Queue", "Send Response"),
        ("Send Response", "Return Record"),
    ])
    return {"id": WF01_ID, "name": "WF-01 — Customer Support Triage", "nodes": nodes, "connections": conns,
            "active": False, "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}


# ----------------------------------------------------------------- WF-06 Shared Human Review
REVIEW_ITEM_JS = r"""// Validate a review request from any workflow and build its row.
const p = $input.first().json;
const SEVERITIES = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'];
const missing = ['origin_workflow', 'company_id'].filter(k => !p[k]);
if (!p.request_id && !p.source_ref) missing.push('request_id or source_ref');
if (missing.length) throw new Error('WF-06 input missing: ' + missing.join(', '));
const ref = p.request_id || p.source_ref;
return [{ json: {
  review_key: p.origin_workflow + ':' + ref,                 // one open review per origin + item
  request_id: p.request_id || null, source_ref: p.request_id ? null : p.source_ref,
  company_id: p.company_id, origin_workflow: p.origin_workflow,
  event_type: p.origin_workflow === 'WF-01' ? 'SUPPORT_ESCALATION' : (p.origin_workflow + '_ESCALATION'),
  severity: SEVERITIES.includes(p.severity) ? p.severity : 'MEDIUM',
  assigned_team: p.assigned_team || null,
  escalation_rule_ids: JSON.stringify(p.rule_ids || []), review_reasons: JSON.stringify(p.reasons || []),
  original_payload: JSON.stringify(p.payload ?? {}),
} }];
"""

DECISION_JS = r"""// Authenticate reviewer (hashed token, REVIEWER role) and validate the decision.
const auth = $input.first().json;
const body = $('Review Decision Webhook').first().json.body || {};
const DECISIONS = ['APPROVED', 'REJECTED', 'REASSIGNED', 'RESOLVED'];
if (!auth.company_id) return [{ json: { valid: false, status: 401, error: 'invalid or missing reviewer token' } }];
const errors = [];
if (!Number.isInteger(body.review_id) || body.review_id < 1) errors.push('review_id must be a positive integer');
if (!DECISIONS.includes(body.decision)) errors.push('decision must be one of ' + DECISIONS.join(', '));
if (body.notes != null && (typeof body.notes !== 'string' || body.notes.length > 2000)) errors.push('notes must be a string up to 2000 chars');
if (errors.length) return [{ json: { valid: false, status: 400, error: errors.join('; ') } }];
if (auth.review_status !== 'PENDING') return [{ json: { valid: false, status: 409, error: 'review not found in your company, or already decided' } }];
return [{ json: { valid: true, review_id: body.review_id, decision: body.decision, notes: body.notes || null,
                  reviewer_id: auth.label, company_id: auth.company_id } }];
"""


def build_wf06() -> dict:
    D = "$('Validate Decision').first().json"
    nodes = [
        sticky("Overview", [0, -320], "## WF-06 Shared Human Review\n**Intake** (called by WF-00…WF-03): one PENDING review per item, with origin, severity and team.\n**Decision** (`POST /webhook/arcvault/review/decision`, reviewer token): records decision, notes, reviewer and time — only for PENDING items of the reviewer's own company.", 620, 200, 4),
        sub_trigger("When Called by Workflow", [0, 0], ["origin_workflow", "company_id", "request_id", "source_ref",
                                                        "severity", "assigned_team", "reasons", "rule_ids", "payload"]),
        code("Validate Review Item", [240, 0], REVIEW_ITEM_JS),
        mysql_write("Save Review Item", [480, 0], "review_queue", {k: f"={{{{ $json.{k} }}}}" for k in [
            "review_key", "request_id", "source_ref", "company_id", "origin_workflow", "event_type", "severity",
            "assigned_team", "escalation_rule_ids", "review_reasons", "original_payload"]} | {"review_status": "PENDING"}),
        code("Review Result", [720, 0], "const p = $('Validate Review Item').first().json;\nreturn [{ json: { review_key: p.review_key, destination_queue: 'HUMAN_REVIEW', review_status: 'PENDING', assigned_team: p.assigned_team, severity: p.severity } }];\n"),
        node("Review Decision Webhook", "n8n-nodes-base.webhook", 2, [0, 300], {
            "httpMethod": "POST", "path": "arcvault/review/decision", "responseMode": "responseNode", "options": {}},
            webhookId=nid("wf06-decision")),
        mysql_query("Authenticate Reviewer", [240, 300],
                    "SELECT t.company_id, t.label, q.review_status FROM company_api_tokens t "
                    "LEFT JOIN review_queue q ON q.review_id = $2 AND q.company_id = t.company_id "
                    "WHERE t.token_sha256 = SHA2($1, 256) AND t.role = 'REVIEWER' AND t.is_active = 1",
                    "={{ [String($json.headers['x-arcvault-token'] || ''), Number($json.body?.review_id) || 0] }}", alwaysOutputData=True),
        code("Validate Decision", [480, 300], DECISION_JS),
        if_node("Decision Valid?", [720, 300], "={{ $json.valid }}"),
        mysql_query("Record Decision", [960, 240],
                    "UPDATE review_queue SET review_status = $1, final_decision = $2, reviewer_notes = $3, reviewer_id = $4, reviewed_at = UTC_TIMESTAMP(3) "
                    "WHERE review_id = $5 AND company_id = $6 AND review_status = 'PENDING'",
                    f"={{{{ [{D}.decision, {D}.decision, {D}.notes, {D}.reviewer_id, {D}.review_id, {D}.company_id] }}}}"),
        node("Respond Decision", "n8n-nodes-base.respondToWebhook", 1.1, [1200, 240], {
            "respondWith": "json",
            "responseBody": f"={{{{ {{ recorded: true, review_id: {D}.review_id, decision: {D}.decision, reviewer_id: {D}.reviewer_id }} }}}}",
            "options": {"responseCode": 200}}),
        node("Respond Rejected", "n8n-nodes-base.respondToWebhook", 1.1, [960, 420], {
            "respondWith": "json", "responseBody": "={{ { recorded: false, error: $json.error } }}",
            "options": {"responseCode": "={{ $json.status }}"}}),
    ]
    conns = connect([("When Called by Workflow", "Validate Review Item"), ("Validate Review Item", "Save Review Item"),
                     ("Save Review Item", "Review Result"),
                     ("Review Decision Webhook", "Authenticate Reviewer"), ("Authenticate Reviewer", "Validate Decision"),
                     ("Validate Decision", "Decision Valid?"), ("Decision Valid?", "Record Decision", 0),
                     ("Decision Valid?", "Respond Rejected", 1), ("Record Decision", "Respond Decision")])
    return {"id": WF06_ID, "name": "WF-06 — Shared Human Review", "nodes": nodes, "connections": conns,
            "active": False, "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}


def main():
    model = ENV.get("OPENROUTER_TRIAGE_MODEL")
    if not model:
        sys.exit("Set OPENROUTER_TRIAGE_MODEL in .env first")
    out = ROOT / "workflows"
    files = {"00_shared_llm_call.json": build_llm_call(), "01_customer_triage.json": build_wf01(model),
             "06_human_review.json": build_wf06()}
    try:
        import build_enterprise  # stages 2+ (optional extensions)
        files.update(build_enterprise.build_all(model))
    except ModuleNotFoundError:
        pass
    for name, wf in files.items():
        (out / name).write_text(json.dumps(wf, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"built {len(files)} workflows (model {model}, test mocks {'ON' if ALLOW_TEST_MOCKS else 'off'}):", ", ".join(files))


if __name__ == "__main__":
    main()
