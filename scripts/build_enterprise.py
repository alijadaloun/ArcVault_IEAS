"""Optional enterprise extensions (WF-00, WF-02..WF-05). Imported by build_workflows.main().
Business logic lives in workflows/src/*.js (unit-tested); this file only wires n8n nodes."""
import json

from build_workflows import WF01_ID as WF01_ID_REF
from build_workflows import (CRED_MYSQL, ROOT, WF06_ID, LLM_ID, call_wf, code, connect, if_node, mysql_query,  # noqa: F401
                             mysql_write, nid, node, prompt_block, respond, sticky, sub_trigger, switch)

WF02_ID, WF03_ID, WF04_ID, WF05_ID, WF00_ID = ("ArcVaultWF02FinO", "ArcVaultWF03Fina", "ArcVaultWF04Know",
                                               "ArcVaultWF05Schd", "ArcVaultWF00Rout")
SRC = lambda name: (ROOT / "workflows" / "src" / f"{name}.js").read_text(encoding="utf-8")  # noqa: E731
EXPLAIN_SYS = prompt_block("SYSTEM PROMPT", "prompts/report_explainer.md")
EXPLAIN_USER = prompt_block("USER TEMPLATE", "prompts/report_explainer.md")


def explain_body_js(model):
    """JS appended to a Calculate node: builds the optional explanation request (prompts/report_explainer.md)."""
    return (f"\nconst EXPLAIN_SYS = {json.dumps(EXPLAIN_SYS)};\nconst EXPLAIN_USER = {json.dumps(EXPLAIN_USER)};\n"
            "const explain_body = { model: " + json.dumps(model) + ", temperature: 0, max_tokens: 3000, "
            "reasoning: { effort: 'low', exclude: true }, usage: { include: true }, messages: [ { role: 'system', content: EXPLAIN_SYS }, "
            "{ role: 'user', content: EXPLAIN_USER.split('{{question}}').join(String(inp.question || 'Summarize this report.'))"
            ".split('{{report}}').join(JSON.stringify(report)) } ] };\n")


def explain_body_expr(model, report_expr, question_expr):
    """LLM body for the optional plain-text explanation (prompts/report_explainer.md)."""
    return ("({ model: " + json.dumps(model) + ", temperature: 0, max_tokens: 3000, reasoning: { effort: 'low', exclude: true }, "
            "usage: { include: true }, messages: [ { role: 'system', content: " + json.dumps(EXPLAIN_SYS) + " }, "
            "{ role: 'user', content: " + json.dumps(EXPLAIN_USER) + ".replace('{{question}}', String(" + question_expr + " || 'Summarize this report.'))"
            ".replace('{{report}}', JSON.stringify(" + report_expr + ")) } ] })")


RETURN_JS = """// Final result: deterministic report + optional LLM explanation (never alters the numbers).
const report = $('{calc}').first().json.report;
let explanation = null;
if ($('Explain with LLM').isExecuted) {{
  const r = $('Explain with LLM').first().json;
  explanation = r.ok ? String(r.content).trim() : null;
}}
return [{{ json: {{ report, explanation, explanation_source: explanation ? 'LLM (numbers from report only)' : null }} }}];
"""


# ----------------------------------------------------------------- WF-02 AI FinOps
FINOPS_JS = SRC("finops") + r"""
// ---- n8n entry
const inp = $('When Called by Workflow').first().json;
const rows = $('Get AI Usage').all().map(i => i.json);
const budget = $('Get AI Budget').first().json;
const report = buildFinopsReport(rows, budget && budget.budget_usd !== undefined ? budget : null,
                                 { company_id: inp.company_id, period: inp.period });
report.generated_at = new Date().toISOString();
"""


def build_wf02(model):
    I = "$('When Called by Workflow').first().json"
    REP = "$('Calculate FinOps Report').first().json.report"
    usage_sql = ("SELECT DATE_FORMAT(created_at, '%Y-%m-%d') AS day, workflow_name, COALESCE(model_returned, model_requested) AS model, "
                 "cost_type, status, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens, "
                 "SUM(total_tokens) AS total_tokens, SUM(cost_usd) AS cost_usd, SUM(cost_usd IS NULL) AS unknown_cost_calls, "
                 "AVG(latency_ms) AS avg_latency_ms FROM llm_calls WHERE company_id = $1 AND DATE_FORMAT(created_at, '%Y-%m') = $2 "
                 "GROUP BY 1, 2, 3, 4, 5")
    nodes = [
        sticky("Overview", [0, -320], "## WF-02 AI FinOps\nSQL over **`llm_calls`** (the single usage source) → deterministic report in code: tokens & spend by model / workflow / day, ACTUAL vs SIMULATED vs UNKNOWN cost, budget utilization (80/90/100 %), alerts, recommendations.\nOver budget → **WF-06**. `save_report` → one stored report per period. `explain` → optional LLM summary.", 640, 200, 4),
        sub_trigger("When Called by Workflow", [0, 0], ["company_id", "period", "save_report", "explain", "question"]),
        mysql_query("Get AI Usage", [240, 0], usage_sql, f"={{{{ [{I}.company_id, {I}.period] }}}}", alwaysOutputData=True),
        mysql_query("Get AI Budget", [480, 0], "SELECT budget_usd FROM ai_budgets WHERE company_id = $1 AND period = $2",
                    f"={{{{ [{I}.company_id, {I}.period] }}}}", alwaysOutputData=True, executeOnce=True),
        code("Calculate FinOps Report", [720, 0], FINOPS_JS + explain_body_js(model) + "return [{ json: { report, explain_body } }];\n"),
        if_node("Budget Alert?", [960, 0], f"={{{{ {REP}.alert_required }}}}"),
        call_wf("Alert Human Review", [1200, -140], WF06_ID, {
            "origin_workflow": "WF-02", "company_id": f"={{{{ {REP}.company_id }}}}", "request_id": "",
            "source_ref": f"={{{{ 'FINOPS:' + {REP}.company_id + ':' + {REP}.period }}}}",
            "severity": f"={{{{ {REP}.budget.status === 'OVER_BUDGET' ? 'HIGH' : 'MEDIUM' }}}}", "assigned_team": "IT_FINOPS",
            "reasons": f"={{{{ {REP}.alerts.map(a => a.code + ': ' + a.message) }}}}", "rule_ids": f"={{{{ {REP}.alerts.map(a => a.code) }}}}",
            "payload": f"={{{{ {REP} }}}}"}),
        if_node("Save Report?", [1440, 0], f"={{{{ {I}.save_report === true || {I}.save_report === 'true' }}}}"),
        mysql_write("Save Report", [1680, -140], "reports", {"company_id": f"={{{{ {REP}.company_id }}}}", "report_type": "FINOPS",
                                                             "period": f"={{{{ {REP}.period }}}}", "report": f"={{{{ JSON.stringify({REP}) }}}}"}),
        if_node("Explain?", [1920, 0], f"={{{{ {I}.explain === true || {I}.explain === 'true' }}}}"),
        call_wf("Explain with LLM", [2160, -140], LLM_ID, {
            "llm_body": "={{ $('Calculate FinOps Report').first().json.explain_body }}", "company_id": f"={{{{ {REP}.company_id }}}}",
            "request_id": "", "workflow_name": "WF-02 AI FinOps", "stage": "report_explanation", "prompt_version": "1.0",
            "started_at_ms": "={{ Date.now() }}", "mock_content": ""}),
        code("Return Report", [2400, 0], RETURN_JS.format(calc="Calculate FinOps Report")),
    ]
    conns = connect([("When Called by Workflow", "Get AI Usage"), ("Get AI Usage", "Get AI Budget"),
                     ("Get AI Budget", "Calculate FinOps Report"), ("Calculate FinOps Report", "Budget Alert?"),
                     ("Budget Alert?", "Alert Human Review", 0), ("Budget Alert?", "Save Report?", 1),
                     ("Alert Human Review", "Save Report?"), ("Save Report?", "Save Report", 0), ("Save Report?", "Explain?", 1),
                     ("Save Report", "Explain?"), ("Explain?", "Explain with LLM", 0), ("Explain?", "Return Report", 1),
                     ("Explain with LLM", "Return Report")])
    return {"id": WF02_ID, "name": "WF-02 — AI FinOps", "nodes": nodes, "connections": conns, "active": False,
            "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}


def build_all(model):
    return {"02_ai_finops.json": build_wf02(model)}


# ----------------------------------------------------------------- WF-03 Financial Intelligence
FINANCE_JS = SRC("finance") + r"""
// ---- n8n entry
const inp = $('When Called by Workflow').first().json;
const [y, m] = String(inp.period).split('-').map(Number);
const periodEnd = new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
const today = new Date().toISOString().slice(0, 10);
const report = buildFinanceReport(
  $('Get Transactions').all().map(i => i.json), $('Get Budgets').all().map(i => i.json),
  $('Get Open Invoices').all().map(i => i.json),
  { company_id: inp.company_id, period: inp.period, as_of: periodEnd < today ? periodEnd : today });
report.generated_at = new Date().toISOString();
"""


def build_wf03(model):
    I = "$('When Called by Workflow').first().json"
    REP = "$('Calculate Financial Report').first().json.report"
    P = f"={{{{ [{I}.company_id, {I}.period] }}}}"
    nodes = [
        sticky("Overview", [0, -320], "## WF-03 Financial Intelligence\nThree **fixed, parameterized** queries (company-scoped) → deterministic report in code: revenue, expenses, profit & margin, period-over-period change, budget vs actual, outstanding/overdue invoices, anomalies.\nHIGH anomaly → **WF-06** (Corporate Finance). The LLM only explains — it never writes SQL or calculates.", 660, 200, 4),
        sub_trigger("When Called by Workflow", [0, 0], ["company_id", "period", "save_report", "explain", "question"]),
        mysql_query("Get Transactions", [240, 0],
                    "SELECT period, kind, category, amount_usd FROM fin_transactions WHERE company_id = $1 AND period IN ($2, "
                    "DATE_FORMAT(DATE_SUB(STR_TO_DATE(CONCAT($2, '-01'), '%Y-%m-%d'), INTERVAL 1 MONTH), '%Y-%m'))", P, alwaysOutputData=True),
        mysql_query("Get Budgets", [480, 0], "SELECT category, budget_usd FROM fin_budgets WHERE company_id = $1 AND period = $2",
                    P, alwaysOutputData=True, executeOnce=True),
        mysql_query("Get Open Invoices", [720, 0],
                    "SELECT invoice_no, customer, amount_usd, issued_on, due_on, paid_on FROM invoices WHERE company_id = $1 AND paid_on IS NULL",
                    f"={{{{ [{I}.company_id] }}}}", alwaysOutputData=True, executeOnce=True),
        code("Calculate Financial Report", [960, 0], FINANCE_JS + explain_body_js(model) + "return [{ json: { report, explain_body } }];\n"),
        if_node("Significant Anomaly?", [1200, 0], f"={{{{ {REP}.escalation_required }}}}"),
        call_wf("Escalate to Finance Review", [1440, -140], WF06_ID, {
            "origin_workflow": "WF-03", "company_id": f"={{{{ {REP}.company_id }}}}", "request_id": "",
            "source_ref": f"={{{{ 'FINANCE:' + {REP}.company_id + ':' + {REP}.period }}}}", "severity": "HIGH",
            "assigned_team": "CORPORATE_FINANCE", "reasons": f"={{{{ {REP}.anomalies.map(a => a.code + ': ' + a.message) }}}}",
            "rule_ids": f"={{{{ {REP}.anomalies.map(a => a.code) }}}}", "payload": f"={{{{ {REP} }}}}"}),
        if_node("Save Report?", [1680, 0], f"={{{{ {I}.save_report === true || {I}.save_report === 'true' }}}}"),
        mysql_write("Save Report", [1920, -140], "reports", {"company_id": f"={{{{ {REP}.company_id }}}}", "report_type": "FINANCE",
                                                             "period": f"={{{{ {REP}.period }}}}", "report": f"={{{{ JSON.stringify({REP}) }}}}"}),
        if_node("Explain?", [2160, 0], f"={{{{ {I}.explain === true || {I}.explain === 'true' }}}}"),
        call_wf("Explain with LLM", [2400, -140], LLM_ID, {
            "llm_body": "={{ $('Calculate Financial Report').first().json.explain_body }}", "company_id": f"={{{{ {REP}.company_id }}}}",
            "request_id": "", "workflow_name": "WF-03 Financial Intelligence", "stage": "report_explanation", "prompt_version": "1.0",
            "started_at_ms": "={{ Date.now() }}", "mock_content": ""}),
        code("Return Report", [2640, 0], RETURN_JS.format(calc="Calculate Financial Report")),
    ]
    conns = connect([("When Called by Workflow", "Get Transactions"), ("Get Transactions", "Get Budgets"),
                     ("Get Budgets", "Get Open Invoices"), ("Get Open Invoices", "Calculate Financial Report"),
                     ("Calculate Financial Report", "Significant Anomaly?"),
                     ("Significant Anomaly?", "Escalate to Finance Review", 0), ("Significant Anomaly?", "Save Report?", 1),
                     ("Escalate to Finance Review", "Save Report?"), ("Save Report?", "Save Report", 0), ("Save Report?", "Explain?", 1),
                     ("Save Report", "Explain?"), ("Explain?", "Explain with LLM", 0), ("Explain?", "Return Report", 1),
                     ("Explain with LLM", "Return Report")])
    return {"id": WF03_ID, "name": "WF-03 — Financial Intelligence", "nodes": nodes, "connections": conns, "active": False,
            "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}


# ----------------------------------------------------------------- WF-05 Scheduled Automation
PLAN_JS = r"""// Decide what to run from the trigger that fired. Known events => no LLM classification.
const now = new Date();
const ym = d => d.toISOString().slice(0, 7);
const prev = ym(new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1)));
const COMPANIES = ['ARCVAULT', 'NORTHWIND'];
let mode = 'MANUAL';
if ($('Daily AI Usage Check').isExecuted) mode = 'DAILY';
if ($('Monthly Finance Report').isExecuted) mode = 'MONTHLY';
// DAILY: month-to-date monitoring (alerts only; WF-06 dedupes one alert per company+period).
// MONTHLY: close the previous month and store one report per period (UNIQUE company+type+period).
// MANUAL (demo): current month, stored once.
const period = mode === 'MONTHLY' ? prev : ym(now);
return COMPANIES.map(c => ({ json: { company_id: c, period, mode, save_report: mode !== 'DAILY' } }));
"""


def build_wf05():
    def sched(name, pos, rule):
        n = node(name, "n8n-nodes-base.scheduleTrigger", 1.2, pos, {"rule": {"interval": [rule]}})
        n["disabled"] = True  # schedules stay OFF until explicitly approved
        return n
    nodes = [
        sticky("Overview", [0, -320], "## WF-05 Scheduled Automation\nKnown, structured events: **no LLM routing**. Calls WF-02 / WF-03 directly for each company.\nSchedules are **disabled** (enable after approval). Use **Manual Run** for demos. Stored reports are unique per company + type + period.", 600, 180, 4),
        sched("Daily AI Usage Check", [0, 0], {"field": "days", "triggerAtHour": 6}),
        sched("Monthly Finance Report", [0, 180], {"field": "months", "triggerAtDayOfMonth": 1, "triggerAtHour": 7}),
        node("Manual Run", "n8n-nodes-base.manualTrigger", 1, [0, 360], {}),
        code("Plan Report Runs", [260, 180], PLAN_JS),
        call_wf("Run AI FinOps", [520, 180], WF02_ID, {"company_id": "={{ $json.company_id }}", "period": "={{ $json.period }}",
                                                      "save_report": "={{ $json.save_report }}", "explain": False, "question": ""}),
    ]
    PL = "$('Plan Report Runs').item.json"
    nodes += [
        if_node("Finance Report Due?", [780, 180], f"={{{{ {PL}.mode !== 'DAILY' }}}}"),
        call_wf("Run Financial Report", [1040, 100], WF03_ID, {"company_id": f"={{{{ {PL}.company_id }}}}", "period": f"={{{{ {PL}.period }}}}",
                                                              "save_report": True, "explain": False, "question": ""}),
    ]
    for n in nodes:
        if n["type"].endswith("executeWorkflow"):
            n["parameters"]["mode"] = "each"
    conns = connect([("Daily AI Usage Check", "Plan Report Runs"), ("Monthly Finance Report", "Plan Report Runs"),
                     ("Manual Run", "Plan Report Runs"), ("Plan Report Runs", "Run AI FinOps"),
                     ("Run AI FinOps", "Finance Report Due?"), ("Finance Report Due?", "Run Financial Report", 0)])
    return {"id": WF05_ID, "name": "WF-05 — Scheduled Automation", "nodes": nodes, "connections": conns, "active": False,
            "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}


# ----------------------------------------------------------------- WF-00 Master Router
ROUTER_SCHEMA = {"type": "object", "additionalProperties": False,
                 "required": ["domain", "confidence_score", "ambiguity_detected", "period", "reason"],
                 "properties": {"domain": {"type": "string", "enum": ["CUSTOMER_SUPPORT", "AI_FINOPS", "FINANCIAL_INTELLIGENCE",
                                                                      "ENTERPRISE_KNOWLEDGE", "UNKNOWN"]},
                                "confidence_score": {"type": "number"}, "ambiguity_detected": {"type": "boolean"},
                                "period": {"type": ["string", "null"]}, "reason": {"type": "string"}}}


def router_validate_js(model):
    from build_workflows import ALLOW_TEST_MOCKS
    return (
        "// Authenticated company + role come from the hashed token lookup, never from the body.\n"
        f"const MODEL = {json.dumps(model)};\nconst ALLOW_TEST_MOCKS = {json.dumps(ALLOW_TEST_MOCKS)};\n"
        f"const SYSTEM_PROMPT = {json.dumps(prompt_block('SYSTEM PROMPT', 'prompts/domain_router.md'))};\n"
        f"const USER_TEMPLATE = {json.dumps(prompt_block('USER TEMPLATE', 'prompts/domain_router.md'))};\n"
        f"const SCHEMA = {json.dumps(ROUTER_SCHEMA)};\n"
        r"""
const auth = $input.first().json;
const b = $('Webhook').first().json.body || {};
if (!auth.company_id) return [{ json: { valid: false, status: 401, errors: ['invalid or missing X-ArcVault-Token'] } }];
const errors = [];
if (typeof b.message !== 'string' || !b.message.trim()) errors.push('message must be a non-empty string');
else if (b.message.length > 5000) errors.push('message exceeds 5000 characters');
if (b.request_id != null && (typeof b.request_id !== 'string' || b.request_id.length > 100)) errors.push('request_id must be a string up to 100 chars');
if (errors.length) return [{ json: { valid: false, status: 400, errors } }];
const today = new Date().toISOString().slice(0, 10);
return [{ json: {
  valid: true, company_id: auth.company_id, role: auth.role, caller_label: auth.label,
  message: b.message.trim(), request_id: b.request_id || null, default_period: today.slice(0, 7),
  llm_body: { model: MODEL, temperature: 0, max_tokens: 3000, reasoning: { effort: 'low', exclude: true }, usage: { include: true },
    messages: [{ role: 'system', content: SYSTEM_PROMPT },
               { role: 'user', content: USER_TEMPLATE.replace('{{today}}', today).replace('{{message}}', b.message.trim()) }],
    response_format: { type: 'json_schema', json_schema: { name: 'domain_route', strict: true, schema: SCHEMA } },
    provider: { require_parameters: true } },
  mock_content: (ALLOW_TEST_MOCKS && typeof b.test_llm_response === 'string') ? b.test_llm_response : '',
} }];
""")


ROUTE_JS = SRC("router") + r"""
// ---- n8n entry: validate the model's proposal, then apply explicit policy.
const v = $('Validate Request').first().json;
const res = $input.first().json;
let llm = null, errors = [];
if (!res.ok) errors = ['LLM call failed: ' + String(res.error || '').slice(0, 120)];
else {
  try { llm = JSON.parse(String(res.content).trim().replace(/^```(?:json)?\s*|\s*```$/g, '')); errors = validateRouterOutput(llm); }
  catch (e) { errors = ['invalid JSON']; }
  if (errors.length) llm = null;
}
const d = decideRoute(llm, { role: v.role, company_id: v.company_id, default_period: v.default_period, llm_errors: errors });
return [{ json: { ...d, classification: llm, company_id: v.company_id, role: v.role,
  router_ref: v.request_id || ('RTR-' + $execution.id) } }];
"""


def build_wf00(model):
    V = "$('Validate Request').first().json"
    D = "$('Apply Routing Rules').first().json"
    nodes = [
        sticky("Overview", [0, -360], "## WF-00 Master Router\n`POST /webhook/arcvault/request` with a company token → **one LLM call** proposes a domain → **code** applies role authorization + confidence ≥ 0.70 → Switch calls the specialized workflow.\nLow confidence / unknown → **WF-06**. Unauthorized → 403 + audited in WF-06.\nScheduled & known structured events bypass this router (WF-05, WF-01 webhook).", 680, 220, 4),
        node("Webhook", "n8n-nodes-base.webhook", 2, [0, 0], {"httpMethod": "POST", "path": "arcvault/request",
                                                             "responseMode": "responseNode", "options": {}}, webhookId=nid("wf00-webhook")),
        mysql_query("Authenticate Caller", [240, 0],
                    "SELECT company_id, role, label FROM company_api_tokens WHERE token_sha256 = SHA2($1, 256) AND is_active = 1",
                    "={{ [String($json.headers['x-arcvault-token'] || '')] }}", alwaysOutputData=True),
        code("Validate Request", [480, 0], router_validate_js(model)),
        if_node("Valid?", [720, 0], "={{ $json.valid }}"),
        node("Respond Rejected", "n8n-nodes-base.respondToWebhook", 1.1, [960, 220], {
            "respondWith": "json", "responseBody": "={{ { error: 'rejected', details: $json.errors } }}",
            "options": {"responseCode": "={{ $json.status }}"}}),
        call_wf("Classify Domain", [960, 0], LLM_ID, {
            "llm_body": f"={{{{ {V}.llm_body }}}}", "company_id": f"={{{{ {V}.company_id }}}}", "request_id": "",
            "workflow_name": "WF-00 Master Router", "stage": "domain_classification", "prompt_version": "1.0",
            "started_at_ms": "={{ Date.now() }}", "mock_content": f"={{{{ {V}.mock_content }}}}"}),
        code("Apply Routing Rules", [1200, 0], ROUTE_JS),
        switch("Route to Workflow", [1440, 0], [(r, f"={{{{ $json.route === '{r}' }}}}") for r in
                                               ["SUPPORT", "FINOPS", "FINANCE", "KNOWLEDGE", "DENIED"]], "HUMAN_REVIEW"),
        call_wf("Customer Support (WF-01)", [1720, -360], WF01_ID_REF, {
            "source": "Web Form", "message": f"={{{{ {V}.message }}}}", "source_event_id": f"={{{{ {V}.request_id }}}}",
            "company_id": f"={{{{ {V}.company_id }}}}"}),
        call_wf("AI FinOps (WF-02)", [1720, -180], WF02_ID, {
            "company_id": f"={{{{ {V}.company_id }}}}", "period": f"={{{{ {D}.period }}}}", "save_report": False,
            "explain": True, "question": f"={{{{ {V}.message }}}}"}),
        call_wf("Financial Intelligence (WF-03)", [1720, 0], WF03_ID, {
            "company_id": f"={{{{ {V}.company_id }}}}", "period": f"={{{{ {D}.period }}}}", "save_report": False,
            "explain": True, "question": f"={{{{ {V}.message }}}}"}),
        call_wf("Enterprise Knowledge (WF-04)", [1720, 180], WF04_ID, {
            "company_id": f"={{{{ {V}.company_id }}}}", "role": f"={{{{ {V}.role }}}}", "question": f"={{{{ {V}.message }}}}"}),
        call_wf("Audit Denied Request", [1720, 360], WF06_ID, {
            "origin_workflow": "WF-00", "company_id": f"={{{{ {V}.company_id }}}}", "request_id": "",
            "source_ref": f"={{{{ 'DENIED:' + {D}.router_ref }}}}", "severity": "LOW", "assigned_team": "SECURITY",
            "reasons": f"={{{{ {D}.reasons }}}}", "rule_ids": "={{ ['UNAUTHORIZED_DOMAIN'] }}",
            "payload": f"={{{{ {{ caller: {V}.caller_label, role: {V}.role, message: {V}.message, classification: {D}.classification }} }}}}"}),
        node("Respond Denied", "n8n-nodes-base.respondToWebhook", 1.1, [1980, 360], {
            "respondWith": "json", "responseBody": f"={{{{ {{ error: 'forbidden', reason: {D}.reasons[0] }} }}}}",
            "options": {"responseCode": 403}}),
        call_wf("Send to Human Review", [1720, 540], WF06_ID, {
            "origin_workflow": "WF-00", "company_id": f"={{{{ {V}.company_id }}}}", "request_id": "",
            "source_ref": f"={{{{ 'ROUTER:' + {D}.router_ref }}}}", "severity": "MEDIUM", "assigned_team": "OPERATIONS",
            "reasons": f"={{{{ {D}.reasons }}}}", "rule_ids": "={{ ['ROUTER_REVIEW'] }}",
            "payload": f"={{{{ {{ message: {V}.message, classification: {D}.classification }} }}}}"}),
        respond("Send Response", [2240, 0],
                f"={{{{ {{ company_id: {V}.company_id, route: {D}.route, domain: {D}.domain, routing_reasons: {D}.reasons, "
                f"classification: {D}.classification, result: $json }} }}}}"),
    ]
    # respond() adds a WF-01 correlation header; not applicable here
    nodes[-1]["parameters"]["options"].pop("responseHeaders", None)
    conns = connect([("Webhook", "Authenticate Caller"), ("Authenticate Caller", "Validate Request"), ("Validate Request", "Valid?"),
                     ("Valid?", "Classify Domain", 0), ("Valid?", "Respond Rejected", 1), ("Classify Domain", "Apply Routing Rules"),
                     ("Apply Routing Rules", "Route to Workflow"),
                     ("Route to Workflow", "Customer Support (WF-01)", 0), ("Route to Workflow", "AI FinOps (WF-02)", 1),
                     ("Route to Workflow", "Financial Intelligence (WF-03)", 2), ("Route to Workflow", "Enterprise Knowledge (WF-04)", 3),
                     ("Route to Workflow", "Audit Denied Request", 4), ("Route to Workflow", "Send to Human Review", 5),
                     ("Audit Denied Request", "Respond Denied")]
                    + [(n, "Send Response") for n in ["Customer Support (WF-01)", "AI FinOps (WF-02)", "Financial Intelligence (WF-03)",
                                                       "Enterprise Knowledge (WF-04)", "Send to Human Review"]])
    return {"id": WF00_ID, "name": "WF-00 — Master Router", "nodes": nodes, "connections": conns, "active": False,
            "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}


KB_COLLECTION = "arcvault_kb"
QDRANT = "http://arcvault-qdrant:6333"
EMBED_MODEL = "nvidia/nemotron-3.5-embed-1b:free"   # verified: 2048-dim, cost 0 (decision log D-013)
KB_SYS = prompt_block("SYSTEM PROMPT", "prompts/knowledge_answer.md")
KB_USER = prompt_block("USER TEMPLATE", "prompts/knowledge_answer.md")
KB_MIN_SCORE = 0.30

CHUNK_JS = r"""// Parse front matter + split each document into ~500-token chunks (75-token overlap), deterministic ids.
const crypto = require('crypto');
const out = [];
for (let i = 0; i < $input.all().length; i++) {
  const text = (await this.helpers.getBinaryDataBuffer(i, 'data')).toString('utf8');
  const m = text.match(/^---\n([\s\S]*?)\n---\n([\s\S]*)$/);
  if (!m) continue;
  const meta = {};
  for (const line of m[1].split('\n')) { const k = line.indexOf(':'); if (k > 0) meta[line.slice(0, k).trim()] = line.slice(k + 1).trim().replace(/^"|"$/g, ''); }
  const words = m[2].split(/\s+/).filter(Boolean);
  const SIZE = 375, OVERLAP = 56;               // ~500 / ~75 tokens at ~0.75 words per token
  for (let s = 0, n = 0; s < words.length; s += SIZE - OVERLAP, n++) {
    const chunk = words.slice(s, s + SIZE).join(' ');
    const h = crypto.createHash('md5').update(meta.document_id + ':' + meta.version + ':' + n).digest('hex');
    out.push({ json: { id: `${h.slice(0,8)}-${h.slice(8,12)}-${h.slice(12,16)}-${h.slice(16,20)}-${h.slice(20)}`,
      document_id: meta.document_id, title: meta.title, version: meta.version, company_id: meta.company_id,
      access_level: meta.access_level, chunk_index: n, text: chunk } });
    if (s + SIZE >= words.length) break;
  }
}
return out;
"""

POINTS_JS = r"""// Pair each chunk with its embedding -> Qdrant points.
const chunks = $('Chunk Documents').all().map(i => i.json);
const data = ($json.data || []).slice().sort((a, b) => a.index - b.index);
if (data.length !== chunks.length) throw new Error(`embedding count ${data.length} != chunk count ${chunks.length}`);
return [{ json: { points: chunks.map((c, k) => ({ id: c.id, vector: data[k].embedding, payload: c })), model: $json.model } }];
"""

SEARCH_BODY_JS = r"""// Access filter is decided by code, never by the model: company (own or ALL) + role access level.
const inp = $('When Called by Workflow').first().json;
const levels = inp.role === 'CUSTOMER' ? ['PUBLIC'] : ['PUBLIC', 'INTERNAL'];
const vector = (($json.data || [])[0] || {}).embedding;
if (!Array.isArray(vector)) return [{ json: { ok: false, error: 'embedding failed' } }];
return [{ json: { ok: true, body: { vector, limit: 4, with_payload: true, score_threshold: __MIN__,
  filter: { must: [ { key: 'company_id', match: { any: [String(inp.company_id), 'ALL'] } },
                    { key: 'access_level', match: { any: levels } } ] } } } }];
"""

ANSWER_REQ_JS = r"""const inp = $('When Called by Workflow').first().json;
const hits = (($json.body || $json).result || []);
const context = hits.map(h => `[${h.payload.document_id}] (${h.payload.title} v${h.payload.version}) ${h.payload.text}`).join('\n\n');
const schema = { type: 'object', additionalProperties: false, required: ['sufficient', 'answer', 'citations'],
  properties: { sufficient: { type: 'boolean' }, answer: { type: 'string' }, citations: { type: 'array', items: { type: 'string' } } } };
const llm_body = { model: __MODEL__, temperature: 0, max_tokens: 3000, reasoning: { effort: 'low', exclude: true }, usage: { include: true },
  provider: { require_parameters: true },
  response_format: { type: 'json_schema', json_schema: { name: 'knowledge_answer', strict: true, schema } },
  messages: [ { role: 'system', content: KB_SYS },
              { role: 'user', content: KB_USER.split('{{question}}').join(String(inp.question || '')).split('{{context}}').join(context) } ] };
return [{ json: { has_evidence: hits.length > 0, llm_body,
  sources: hits.map(h => ({ document_id: h.payload.document_id, title: h.payload.title, version: h.payload.version, score: Math.round(h.score * 1000) / 1000 })) } }];
"""

CHECK_JS = r"""// Accept the answer only if it is grounded: valid JSON, sufficient, and every citation was retrieved.
const req = $('Prepare Answer').first().json;
const r = $json;
const retrieved = new Set(req.sources.map(s => s.document_id));
let parsed = null;
try { parsed = JSON.parse(r.content); } catch (e) { parsed = null; }
const ok = r.ok && parsed && parsed.sufficient === true && typeof parsed.answer === 'string' && parsed.answer.trim()
  && Array.isArray(parsed.citations) && parsed.citations.length > 0 && parsed.citations.every(c => retrieved.has(c));
if (!ok) return [{ json: { status: 'INSUFFICIENT_EVIDENCE', answer: null, citations: [], sources: req.sources,
  note: !r.ok ? 'LLM unavailable: ' + r.error : 'The knowledge base does not support a grounded answer.' } }];
return [{ json: { status: 'ANSWERED', answer: parsed.answer.trim(), citations: [...new Set(parsed.citations)], sources: req.sources } }];
"""


WF04 = {}


def build_wf04(model):
    I = "$('When Called by Workflow').first().json"
    embed = lambda name, pos, body, **x: node(name, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "method": "POST", "url": "https://openrouter.ai/api/v1/embeddings",
        "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
        "sendBody": True, "specifyBody": "json", "jsonBody": body, "options": {"timeout": 60000}},
        credentials={"httpHeaderAuth": {"id": "ArcVaultORouter1", "name": "OpenRouter API"}}, retryOnFail=True, maxTries=2, waitBetweenTries=4000, **x)
    qdrant = lambda name, pos, method, path, body, **x: node(name, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "method": method, "url": QDRANT + path, "sendBody": True, "specifyBody": "json", "jsonBody": body, "options": {"timeout": 30000}}, **x)
    nodes = [
        sticky("Overview", [0, -420], "## WF-04 Enterprise Knowledge (RAG)\nDocuments are indexed by **WF-04a** (manual).\n**Ask (from WF-00):** embed question → Qdrant search filtered by **company + role access level** → one grounded LLM answer → code checks every citation was retrieved, else `INSUFFICIENT_EVIDENCE`.", 760, 200, 4),
        sub_trigger("When Called by Workflow", [0, 160], ["company_id", "role", "question"]),
        embed("Embed Question", [240, 160], "={{ JSON.stringify({ model: " + json.dumps(EMBED_MODEL) + ", input: [String($json.question || '')] }) }}"),
        code("Build Search", [480, 160], SEARCH_BODY_JS.replace("__MIN__", str(KB_MIN_SCORE))),
        qdrant("Search Knowledge", [720, 160], "POST", f"/collections/{KB_COLLECTION}/points/search", "={{ JSON.stringify($json.body) }}", retryOnFail=True, maxTries=3, waitBetweenTries=2000),
        code("Prepare Answer", [960, 160], f"const KB_SYS = {json.dumps(KB_SYS)};\nconst KB_USER = {json.dumps(KB_USER)};\n"
             + ANSWER_REQ_JS.replace("__MODEL__", json.dumps(model))),
        if_node("Evidence Found?", [1200, 160], "={{ $json.has_evidence }}"),
        call_wf("Generate Grounded Answer", [1440, 60], LLM_ID, {
            "llm_body": "={{ $json.llm_body }}", "company_id": f"={{{{ {I}.company_id }}}}", "request_id": "",
            "workflow_name": "WF-04 Enterprise Knowledge", "stage": "grounded_answer", "prompt_version": "1.0",
            "started_at_ms": "={{ Date.now() }}", "mock_content": ""}),
        code("Check Citations", [1680, 60], CHECK_JS),
        code("No Evidence", [1440, 280], "return [{ json: { status: 'INSUFFICIENT_EVIDENCE', answer: null, citations: [], sources: [], note: 'No accessible document matched the question.' } }];\n"),
    ]
    conns = connect([
                     ("When Called by Workflow", "Embed Question"), ("Embed Question", "Build Search"), ("Build Search", "Search Knowledge"),
                     ("Search Knowledge", "Prepare Answer"), ("Prepare Answer", "Evidence Found?"),
                     ("Evidence Found?", "Generate Grounded Answer", 0), ("Evidence Found?", "No Evidence", 1),
                     ("Generate Grounded Answer", "Check Citations")])
    idx = [sticky("Overview", [0, -420], "## WF-04a Knowledge Indexing (manual)\nRead synthetic `knowledge_base/*.md` → chunk (~500 tokens, 75 overlap, deterministic ids) → free embeddings (2048-dim) → upsert into Qdrant `arcvault_kb`. Re-running updates the same points.", 640, 160, 4)] + [
        node("Index Knowledge Base", "n8n-nodes-base.manualTrigger", 1, [0, 0], {}),
        qdrant("Create Collection", [240, 0], "PUT", f"/collections/{KB_COLLECTION}",
               '={{ JSON.stringify({ vectors: { size: 2048, distance: "Cosine" } }) }}', onError="continueRegularOutput"),
        node("Read Knowledge Files", "n8n-nodes-base.readWriteFile", 1, [480, 0],
             {"operation": "read", "fileSelector": "/data/knowledge_base/*.md", "options": {}}, executeOnce=True),
        code("Chunk Documents", [720, 0], CHUNK_JS),
        embed("Embed Chunks", [960, 0], "={{ JSON.stringify({ model: " + json.dumps(EMBED_MODEL) + ", input: $input.all().map(i => i.json.text) }) }}", executeOnce=True),
        code("Build Points", [1200, 0], POINTS_JS),
        qdrant("Upsert to Qdrant", [1440, 0], "PUT", f"/collections/{KB_COLLECTION}/points?wait=true",
               "={{ JSON.stringify({ points: $json.points }) }}"),
    ]
    WF04["index"] = {"id": "ArcVaultWF04Indx", "name": "WF-04a — Knowledge Indexing", "nodes": idx,
    "connections": connect([("Index Knowledge Base", "Create Collection"), ("Create Collection", "Read Knowledge Files"),
                     ("Read Knowledge Files", "Chunk Documents"), ("Chunk Documents", "Embed Chunks"), ("Embed Chunks", "Build Points"),
                     ("Build Points", "Upsert to Qdrant")
                     ]), "active": False, "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}
    return {"id": WF04_ID, "name": "WF-04 — Enterprise Knowledge", "nodes": nodes, "connections": conns, "active": False,
            "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}


def build_all(model):  # noqa: F811
    return {"04_enterprise_knowledge.json": build_wf04(model), "04a_knowledge_indexing.json": WF04["index"], "02_ai_finops.json": build_wf02(model), "03_financial_intelligence.json": build_wf03(model),
            "05_scheduled_automation.json": build_wf05(), "00_master_router.json": build_wf00(model)}
