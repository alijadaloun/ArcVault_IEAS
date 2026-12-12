// ArcVault AI demo dashboard. Display only: every decision comes from the n8n workflows.
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const NA = '<span class="na">unavailable</span>';
const show = v => (v === null || v === undefined || v === '') ? NA : esc(v);
const usd = v => (typeof v === 'number') ? '$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : NA;
const pct = v => (typeof v === 'number') ? `${v > 0 ? '+' : ''}${v}%` : NA;

// ---------------------------------------------------------------- static content (descriptions only)
const MODULES = [
  ['assessment', 'WF-01', 'Customer Support Triage', 'Validates the message, classifies it with one LLM call (category, priority, confidence), extracts entities, applies the deterministic routing and escalation policy, stores the ticket and sends it to a team queue or to human review.', 'Webhook · Shared LLM · MySQL · WF-06'],
  ['shared', 'LLM', 'Shared LLM Call', 'The single gateway to OpenRouter (free model). It retries, interprets the response and writes one usage row to llm_calls for every call.', 'OpenRouter · MySQL'],
  ['shared', 'WF-06', 'Shared Human Review', 'Receives escalations from every workflow (one pending item each). Authorized reviewers record decisions through an authenticated webhook.', 'MySQL review_queue'],
  ['ext', 'WF-00', 'Master Router', 'Authenticates a company token, asks the LLM which domain fits, and lets code apply the role permissions and the 0.70 confidence rule before calling a workflow.', 'Webhook · Shared LLM · WF-01..04 · WF-06'],
  ['ext', 'WF-02', 'AI FinOps', 'Deterministic AI spend vs budget per company and month (ACTUAL, SIMULATED and UNKNOWN costs kept separate), with alerts and an optional LLM explanation.', 'MySQL llm_calls · ai_budgets'],
  ['ext', 'WF-03', 'Financial Intelligence', 'Deterministic P&L, budget variance, overdue invoices and anomaly detection on synthetic ledgers. Significant anomalies escalate to finance.', 'MySQL fin_* · invoices'],
  ['ext', 'WF-04', 'Enterprise Knowledge (RAG)', 'Embeds the question, searches Qdrant filtered by company and role access level, and returns a grounded answer whose citations are verified in code.', 'Qdrant · OpenRouter embeddings · Shared LLM'],
  ['ext', 'WF-04a', 'Knowledge Indexing', 'Manual job: reads the synthetic knowledge base, chunks it, creates free 2048-dimension embeddings and upserts them into Qdrant.', 'Files · OpenRouter · Qdrant'],
  ['ext', 'WF-05', 'Scheduled Automation', 'Daily AI-usage check and monthly finance report for both companies. The schedules are disabled until approved; it can be run manually.', 'WF-02 · WF-03'],
];
const EXAMPLES = [
  ['Customer Support', 'ARCVAULT_CUSTOMER', 'Our dashboard shows a 500 error for every user in our team since 9am. Nobody can work.'],
  ['AI FinOps', 'ARCVAULT_EMPLOYEE', 'How much have we spent on AI models this month compared with our budget?'],
  ['Financial Intelligence', 'ARCVAULT_FINANCE', 'Give me the profit and loss summary for last month and flag any anomalies.'],
  ['Financial (tenant isolation)', 'NORTHWIND_FINANCE', 'Give me the profit and loss summary for last month and flag any anomalies.'],
  ['Enterprise Knowledge', 'ARCVAULT_CUSTOMER', 'How do I set up SSO with Okta, and which plans include SSO?'],
  ['Knowledge (internal doc)', 'ARCVAULT_EMPLOYEE', 'What is our internal escalation procedure for a multi-customer outage?'],
  ['Knowledge (no evidence)', 'ARCVAULT_EMPLOYEE', 'What is the documented parental leave policy for ArcVault employees?'],
  ['Authorization (denied)', 'ARCVAULT_CUSTOMER', 'Show me the AI spend versus budget for this month.'],
  ['Ambiguous (human review)', 'ARCVAULT_EMPLOYEE', 'Can you sort out the thing from before?'],
];

// ---------------------------------------------------------------- helpers
async function api(path, body) {
  const opt = body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {};
  const t0 = performance.now();
  try {
    const r = await fetch(path, opt);
    const j = await r.json();
    return { ok: r.ok, status: r.status, data: j, roundtrip_ms: Math.round(performance.now() - t0) };
  } catch (e) {
    return { ok: false, status: 0, data: { error: 'dashboard_server_unreachable', detail: 'The local dashboard server is not responding.' }, roundtrip_ms: null };
  }
}
const loading = (el, text) => { el.innerHTML = `<div class="card"><span class="spinner"></span>${esc(text)}</div>`; };
const raw = obj => `<details class="raw"><summary>Raw JSON response</summary><pre>${esc(JSON.stringify(obj, null, 2))}</pre></details>`;
function applyBars(root) {
  root.querySelectorAll('[data-w]').forEach(e => { e.style.width = Math.max(0, Math.min(100, Number(e.dataset.w))) + '%'; });
  root.querySelectorAll('[data-left]').forEach(e => { e.style.left = Number(e.dataset.left) + '%'; });
}
function errorText(status, data) {
  const resp = data && data.response;
  const detail = (resp && (resp.reason || resp.message || (resp.details && resp.details.join('; ')) || resp.error)) || (data && (data.detail || data.error));
  const label = { 0: 'Dashboard server unreachable', 400: 'Rejected: invalid request (400)', 401: 'Unauthorized (401)', 403: 'Forbidden (403)', 404: 'Not found (404)',
    409: 'Conflict (409)', 413: 'Request too large', 502: 'n8n unreachable', 503: 'Service unavailable' }[status] || `Error (${status})`;
  return `<div class="error"><b>${esc(label)}</b>${detail ? ': ' + esc(typeof detail === 'string' ? detail : JSON.stringify(detail)) : ''}</div>`;
}
function head(res, live = true) {
  const d = res.data || {};
  const cls = res.ok ? 'ok' : (res.status === 403 || res.status === 409 ? 'warn' : 'bad');
  return `<div class="result-head"><span class="status ${cls}">HTTP ${esc(d.upstream_status ?? res.status)}</span>
    <span class="tag">Workflow time: ${d.duration_ms != null ? esc(d.duration_ms) + ' ms' : 'unavailable'}</span>
    ${live ? '<span class="tag live">Live execution result</span>' : ''}</div>`;
}
const step = (cls, title, sub) => `<div class="step ${cls}"><b>${esc(title)}</b>${sub ? `<small>${sub}</small>` : ''}</div>`;
const pathBox = steps => `<div class="section"><label>Observed execution path <span class="tag observed">derived only from fields in this response</span></label>
  <div class="path">${steps.join('<span class="arrow">→</span>')}</div></div>`;

function confidenceBar(c, threshold = 0.70) {
  if (typeof c !== 'number') return NA;
  const cls = c < threshold ? 'low' : '';
  return `<span>${(c * 100).toFixed(0)}%</span><div class="bar"><div class="fill ${cls}" data-w="${c * 100}"></div><div class="mark" data-left="${threshold * 100}" title="Policy review threshold ${threshold}"></div></div>
    <div class="bar-cap"><span>0</span><span>review threshold ${threshold}</span><span>1.0</span></div>`;
}

// ---------------------------------------------------------------- renderers
function renderTriage(rec, { duplicate = false } = {}) {
  const c = rec.classification || {}, e = rec.escalation || {}, r = rec.routing || {}, en = (rec.enrichment || {}).entities || {};
  const m = rec.processing_metadata || {}, cm = rec.computed_metrics || {};
  const ents = Object.entries(en).filter(([, v]) => v !== null && !(Array.isArray(v) && !v.length))
    .map(([k, v]) => `<span class="chip"><b>${esc(k.replace(/_/g, ' '))}</b>${esc(Array.isArray(v) ? v.join(', ') : v)}</span>`).join('') || '<span class="na">none extracted</span>';
  const cost = m.cost_usd === 0 ? '$0.00 <small>(provider-reported, free model)</small>' : typeof m.cost_usd === 'number' ? usd(m.cost_usd) : NA;
  return `
  <div class="grid">
    <div class="kpi"><label>Category</label><span>${show(c.category)}</span><small>${c.provenance ? ' · ' + esc(c.provenance) : ''}</small></div>
    <div class="kpi"><label>Priority</label><span>${c.priority ? `<span class="prio ${esc(c.priority)}">${esc(c.priority)}</span>` : NA}</span></div>
    <div class="kpi"><label>Confidence</label>${confidenceBar(c.confidence_score)}</div>
    <div class="kpi"><label>Assigned team / queue</label><span>${show(r.destination_queue)}</span><small>${r.recommended_queue && r.recommended_queue !== r.destination_queue ? 'recommended: ' + esc(r.recommended_queue) : ''}</small></div>
  </div>
  <div class="escalate ${e.required ? '' : 'none'}"><b>${e.required ? 'Escalated to human review' : 'No escalation required'}</b>${e.review_status ? ` · review status ${esc(e.review_status)}` : ''}
    ${(e.reasons || []).length ? `<ul class="reasons">${e.reasons.map((x, i) => `<li>${esc(x)} ${e.rule_ids && e.rule_ids[i] ? `<span class="chip">${esc(e.rule_ids[i])}</span>` : ''}</li>`).join('')}</ul>` : ''}</div>
  <div class="section"><label>Summary</label>${show(rec.summary)}</div>
  <div class="section"><label>Routing reason</label>${show(r.routing_reason)}</div>
  <div class="section"><label>Extracted entities</label><div class="chips">${ents}</div></div>
  ${cm.billing_discrepancy_usd != null ? `<div class="section"><label>Billing discrepancy (computed in code)</label>${usd(cm.billing_discrepancy_usd)}</div>` : ''}
  <div class="grid">
    <div class="kpi"><label>Request ID</label><span>${show(rec.request_id)}</span></div>
    <div class="kpi"><label>LLM latency</label><span>${m.latency_ms != null ? esc(m.latency_ms) + ' ms' : NA}</span></div>
    <div class="kpi"><label>Tokens in / out</label><span>${m.input_tokens != null ? esc(m.input_tokens) + ' / ' + esc(m.output_tokens) : NA}</span></div>
    <div class="kpi"><label>Cost</label><span>${cost}</span></div>
  </div>
  ${duplicate ? '<p class="hint">Duplicate request: WF-01 returned the stored ticket. No new LLM call was made.</p>' : ''}`;
}

function triagePath(rec, duplicate) {
  const c = rec.classification || {}, e = rec.escalation || {}, r = rec.routing || {};
  const s = [step('assessment', 'WF-01 Webhook', 'authenticated')];
  if (duplicate) return s.concat(step('ok', 'Existing ticket found', 'deduplicated'));
  s.push(step('', 'Shared LLM Call', c.provenance ? 'classification · ' + esc(c.provenance) : NA));
  s.push(step('', 'Policy rules', `confidence ${typeof c.confidence_score === 'number' ? c.confidence_score : 'n/a'}`));
  s.push(step(e.required ? 'review' : 'ok', e.required ? 'WF-06 Human Review' : `Queue: ${esc(r.destination_queue || 'n/a')}`, e.required ? esc(e.review_status || '') : 'dispatched'));
  return s;
}

function renderFinops(rep, explanation) {
  const b = rep.budget || {}, t = rep.totals || {};
  const util = b.utilization_pct, cls = util > 100 ? 'over' : util >= 80 ? 'mid' : '';
  return `<div class="section"><span class="tag synthetic">Synthetic business data</span><span class="tag">Calculated deterministically in WF-02</span></div>
  <div class="grid">
    <div class="kpi"><label>Period</label><span>${show(rep.period)}</span><small> ${esc(rep.company_id || '')}</small></div>
    <div class="kpi"><label>Spend / budget</label><span>${usd(b.spend_usd)}</span><small> of ${usd(b.budget_usd)}</small>
      ${typeof util === 'number' ? `<div class="bar"><div class="fill ${cls}" data-w="${util}"></div></div><div class="bar-cap"><span>${util}% used</span><span>${esc(b.status || '')}</span></div>` : ''}</div>
    <div class="kpi"><label>Actual cost (live)</label><span>${usd(t.cost_actual_usd)}</span></div>
    <div class="kpi"><label>Simulated cost</label><span>${usd(t.cost_simulated_usd)}</span><small> ${t.simulated_calls ?? ''} synthetic rows</small></div>
    <div class="kpi"><label>Calls / failed</label><span>${show(t.calls)} / ${show(t.failed_calls)}</span></div>
    <div class="kpi"><label>Unknown-cost calls</label><span>${show(t.unknown_cost_calls)}</span></div>
  </div>
  ${list('Alerts', (rep.alerts || []).map(a => `<span class="sev ${esc(a.severity)}">${esc(a.severity)}</span> ${esc(a.message || a.type || JSON.stringify(a))}`))}
  ${list('Recommendations', (rep.recommendations || []).map(esc))}
  ${explain(explanation)}${notes(rep.data_notes)}`;
}

function renderFinance(rep, explanation) {
  if (rep.data_available === false) return `<div class="section"><span class="tag synthetic">Synthetic business data</span></div><p>No financial data for ${esc(rep.period)}.</p>`;
  const c = rep.current || {}, ch = rep.change_pct || {}, inv = rep.outstanding_invoices || {};
  return `<div class="section"><span class="tag synthetic">Synthetic business data</span><span class="tag">Calculated deterministically in WF-03</span></div>
  <div class="grid">
    <div class="kpi"><label>Revenue · ${esc(rep.period || '')}</label><span>${usd(c.revenue_usd)}</span><small> ${pct(ch.revenue)}</small></div>
    <div class="kpi"><label>Expenses</label><span>${usd(c.expenses_usd)}</span><small> ${pct(ch.expenses)}</small></div>
    <div class="kpi"><label>Profit</label><span>${usd(c.profit_usd)}</span><small> ${pct(ch.profit)}</small></div>
    <div class="kpi"><label>Margin</label><span>${typeof c.profit_margin_pct === 'number' ? esc(c.profit_margin_pct) + '%' : NA}</span></div>
    <div class="kpi"><label>Overdue invoices</label><span>${show(inv.overdue_count)}</span><small> ${usd(inv.overdue_usd)}</small></div>
  </div>
  ${list('Anomalies', (rep.anomalies || []).map(a => `<span class="sev ${esc(a.severity)}">${esc(a.severity)}</span> ${esc(a.message || a.type || JSON.stringify(a))}`))}
  ${(rep.budget_vs_actual || []).length ? `<div class="section"><label>Budget vs actual</label><table class="mini"><tr><th>Category</th><th>Budget</th><th>Actual</th><th>Variance</th></tr>
    ${rep.budget_vs_actual.map(b => `<tr><td>${esc(b.category)}</td><td>${usd(b.budget_usd)}</td><td>${usd(b.actual_usd)}</td><td>${usd(b.variance_usd)} (${pct(b.variance_pct)})</td></tr>`).join('')}</table></div>` : ''}
  ${explain(explanation)}${notes(rep.data_notes)}`;
}

function renderKnowledge(res) {
  const cited = new Set(res.citations || []);
  const status = res.status === 'ANSWERED' ? 'ok' : 'warn';
  return `<div class="result-head"><span class="status ${status}">${esc(res.status || 'unknown')}</span><span class="tag">Answer grounded in retrieved documents only</span></div>
  ${res.answer ? `<div class="section"><label>Answer</label><div class="answer">${esc(res.answer)}<div class="chips">${[...cited].map(c => `<span class="cite">${esc(c)}</span>`).join('')}</div></div></div>`
               : `<div class="escalate">${esc(res.note || 'No grounded answer.')}</div>`}
  <div class="section"><label>Retrieved sources (Qdrant similarity, already filtered by company and access level)</label>
    ${(res.sources || []).length ? res.sources.map(s => `<div class="source ${cited.has(s.document_id) ? 'cited' : ''}"><span>${esc(s.document_id)}${cited.has(s.document_id) ? ' ✓ cited' : ''}</span>
      <span>${esc(s.title)} v${esc(s.version)}</span><span>${typeof s.score === 'number' ? s.score.toFixed(3) : 'n/a'}<div class="bar"><div class="fill" data-w="${(s.score || 0) * 100}"></div></div></span></div>`).join('')
      : '<span class="na">No accessible document matched.</span>'}</div>`;
}

const list = (label, items) => items.length ? `<div class="section"><label>${label}</label><ul class="reasons">${items.map(i => `<li>${i}</li>`).join('')}</ul></div>` : '';
const explain = x => `<div class="section"><label>LLM explanation <span class="tag">optional · numbers come from the report above</span></label>${x ? `<div class="answer">${esc(x)}</div>` : NA}</div>`;
const notes = n => (n || []).length ? `<p class="hint">${n.map(esc).join(' ')}</p>` : '';

// ---------------------------------------------------------------- tabs + health
document.querySelectorAll('#tabs button').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('#tabs button').forEach(x => x.classList.toggle('active', x === b));
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === b.dataset.tab));
}));
(async () => {  // reachability only, no model calls
  const r = await api('/api/health');
  document.querySelectorAll('#health span').forEach(s => s.classList.add(r.ok && r.data[s.dataset.svc] ? 'up' : 'down'));
})();
$('#modules').innerHTML = MODULES.map(([k, id, name, desc, deps]) => `<div class="module ${k}"><span class="badge ${k}">${k === 'assessment' ? 'Assessment' : k === 'shared' ? 'Shared' : 'Extension'} · ${id}</span>
  <h3>${esc(name)}</h3><p>${esc(desc)}</p><div class="meta">${esc(deps)}</div></div>`).join('');

// ---------------------------------------------------------------- assessment tab
let SAMPLES = [];
const CHECKS = [['category', r => r.classification?.category], ['priority', r => r.classification?.priority],
  ['destination_queue', r => r.routing?.destination_queue], ['escalation_required', r => r.escalation?.required]];

async function loadSamples() {
  const r = await api('/api/samples');
  if (!r.ok) { $('#sampleRows').innerHTML = `<tr><td colspan="6">${errorText(r.status, r.data)}</td></tr>`; return; }
  SAMPLES = r.data.requests;
  $('#sampleRows').innerHTML = SAMPLES.map((s, i) => `<tr id="row${i}"><td><b>${esc(s.request_id)}</b><br><small class="muted">${esc(s.source)}</small></td>
    <td class="msg">${esc(s.message)}</td>
    <td class="kv">${CHECKS.map(([k]) => `${esc(k.replace('_required', '').replace('destination_', ''))}: <b>${esc(s.expected[k])}</b>`).join('<br>')}</td>
    <td class="kv actual"><span class="muted">not run</span></td><td><span class="verdict none">—</span></td>
    <td><button data-run="${i}">Run</button></td></tr>`).join('');
  document.querySelectorAll('[data-run]').forEach(b => b.addEventListener('click', () => runSample(Number(b.dataset.run), b)));
}

async function runSample(i, btn) {
  const s = SAMPLES[i], row = $('#row' + i);
  document.querySelectorAll('.samples tr').forEach(r => r.classList.toggle('selected', r === row));
  btn.disabled = true; row.querySelector('.actual').innerHTML = '<span class="spinner"></span>running…';
  const res = await sendTriage(s.source, s.message, `${s.request_id} · ${s.source}`);
  btn.disabled = false;
  const rec = res.ok ? (res.data.response.record || res.data.response) : null;
  if (!rec || !rec.classification) { row.querySelector('.actual').innerHTML = '<span class="check bad">no result</span>'; row.cells[4].innerHTML = '<span class="verdict fail">ERROR</span>'; return; }
  let pass = true;
  row.querySelector('.actual').innerHTML = CHECKS.map(([k, get]) => {
    const a = get(rec), ok = a === s.expected[k]; pass = pass && ok;
    return `<span class="check ${ok ? 'ok' : 'bad'}">${ok ? '✓' : '✗'} ${esc(a ?? 'n/a')}</span>`;
  }).join('');
  row.cells[4].innerHTML = `<span class="verdict ${pass ? 'pass' : 'fail'}">${pass ? 'PASS' : 'FAIL'}</span>`;
}

async function sendTriage(source, message, title) {
  const out = $('#triageOut');
  loading(out, `Sending ${title} to WF-01 (live free-model call, usually 5–60 s)…`);
  const res = await api('/api/triage', { source, message });
  const resp = res.data.response;
  if (!res.ok || !resp || resp.error) { out.innerHTML = `<div class="card">${head(res)}${errorText(res.data.upstream_status || res.status, res.data)}${raw(res.data)}</div>`; return res; }
  const dup = !!resp.duplicate, rec = resp.record || resp;
  out.innerHTML = `<div class="card"><div class="card-head"><h2>Result · ${esc(title)}</h2><span class="badge assessment">Assessment · WF-01</span></div>
    ${head(res)}${pathBox(triagePath(rec, dup))}${renderTriage(rec, { duplicate: dup })}${raw(resp)}</div>`;
  applyBars(out); out.scrollIntoView({ behavior: 'smooth', block: 'start' });
  return res;
}
$('#triageSend').addEventListener('click', async e => {
  const msg = $('#triageMsg').value.trim();
  if (!msg) return ($('#triageOut').innerHTML = '<div class="error">Type a message first.</div>');
  e.target.disabled = true; await sendTriage($('#triageSource').value, msg, 'custom request'); e.target.disabled = false;
});

// ---------------------------------------------------------------- playground tab
$('#examples').innerHTML = EXAMPLES.map(([k, p, m], i) => `<button class="example" data-ex="${i}"><b>${esc(k)}</b>${esc(m)}<br><small class="muted">as ${esc(p.replace('_', ' · ').toLowerCase())}</small></button>`).join('');
document.querySelectorAll('[data-ex]').forEach(b => b.addEventListener('click', () => {
  const [, p, m] = EXAMPLES[Number(b.dataset.ex)]; $('#profile').value = p; $('#reqMsg').value = m; $('#reqMsg').focus();
}));

const TARGET = { SUPPORT: 'WF-01 Support Triage', FINOPS: 'WF-02 AI FinOps', FINANCE: 'WF-03 Financial Intelligence', KNOWLEDGE: 'WF-04 Knowledge (RAG)', HUMAN_REVIEW: 'WF-06 Human Review' };

function routerPath(res) {
  const st = res.data.upstream_status ?? res.status, d = res.data.response || {};
  const s = [step('', 'Local proxy', 'identity → token (server-side)')];
  if (st === 401 || st === 400) return s.concat(step('stop', 'WF-00 rejected', `HTTP ${st}`));
  if (st === 403) return s.concat(step('ext', 'WF-00 authenticated'), step('stop', 'Denied by role rules', esc(d.reason || '')));
  if (!res.ok) return s.concat(step('stop', 'Failed', `HTTP ${st}`));
  const c = d.classification || {}, r = d.result || {};
  s.push(step('ext', 'WF-00 authenticated', esc(d.company_id || '')));
  s.push(step('', 'Shared LLM: domain', `${esc(c.domain || 'n/a')} · ${typeof c.confidence_score === 'number' ? c.confidence_score : 'n/a'}`));
  s.push(step(d.route === 'HUMAN_REVIEW' ? 'review' : 'ok', 'Routing rules', `route ${esc(d.route || 'n/a')}`));
  if (TARGET[d.route]) s.push(step(d.route === 'HUMAN_REVIEW' ? 'review' : 'ext', TARGET[d.route], d.route === 'HUMAN_REVIEW' ? esc(r.review_status || '') : ''));
  if (d.route === 'KNOWLEDGE') s.push(step('', 'Qdrant search', `${(r.sources || []).length} source(s)`), step(r.status === 'ANSWERED' ? 'ok' : 'review', esc(r.status || 'n/a')));
  if (d.route === 'SUPPORT' && r.escalation) s.push(step(r.escalation.required ? 'review' : 'ok', r.escalation.required ? 'WF-06 Human Review' : `Queue: ${esc(r.routing?.destination_queue || 'n/a')}`));
  const rep = r.report || {};
  if (d.route === 'FINOPS' && rep.alert_required) s.push(step('review', 'WF-06 FinOps alert', 'budget alert raised'));
  if (d.route === 'FINANCE' && rep.escalation_required) s.push(step('review', 'WF-06 Finance review', 'HIGH anomaly'));
  return s;
}

$('#reqSend').addEventListener('click', async e => {
  const out = $('#reqOut'), msg = $('#reqMsg').value.trim(), profile = $('#profile').value;
  if (!msg) return (out.innerHTML = '<div class="error">Type a message or pick an example.</div>');
  e.target.disabled = true; loading(out, 'Sending to WF-00 (live free-model calls, usually 10–90 s)…');
  const res = await api('/api/request', { profile, message: msg });
  e.target.disabled = false;
  const d = res.data.response || {}, r = d.result || {};
  let body = '';
  if (!res.ok) body = errorText(res.data.upstream_status || res.status, res.data);
  else {
    const c = d.classification || {};
    body = `<div class="grid"><div class="kpi"><label>Route</label><span>${show(d.route)}</span></div>
      <div class="kpi"><label>Domain (LLM proposal)</label><span>${show(c.domain)}</span></div>
      <div class="kpi"><label>Router confidence</label>${confidenceBar(c.confidence_score)}</div>
      <div class="kpi"><label>Company (from token)</label><span>${show(d.company_id)}</span></div></div>
      ${c.reason ? `<div class="section"><label>Router reason</label>${esc(c.reason)}</div>` : ''}
      ${(d.routing_reasons || []).length ? `<div class="escalate"><b>Routing reasons</b><ul class="reasons">${d.routing_reasons.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}`;
    if (d.route === 'SUPPORT' && r.classification) body += `<h3>WF-01 result</h3>${renderTriage(r)}`;
    else if (d.route === 'FINOPS' && r.report) body += `<h3>WF-02 AI FinOps report</h3>${renderFinops(r.report, r.explanation)}`;
    else if (d.route === 'FINANCE' && r.report) body += `<h3>WF-03 Financial report</h3>${renderFinance(r.report, r.explanation)}`;
    else if (d.route === 'KNOWLEDGE') body += `<h3>WF-04 Knowledge answer</h3>${renderKnowledge(r)}`;
    else if (d.route === 'HUMAN_REVIEW') body += `<div class="escalate"><b>Sent to WF-06 Human Review</b> · status ${show(r.review_status)} · team ${show(r.assigned_team)} · severity ${show(r.severity)}</div>`;
  }
  out.innerHTML = `<div class="card"><div class="card-head"><h2>Result</h2><span class="badge ext">Enterprise · WF-00</span></div>${head(res)}${pathBox(routerPath(res))}${body}${raw(res.data.response ?? res.data)}</div>`;
  applyBars(out); out.scrollIntoView({ behavior: 'smooth', block: 'start' });
});

// ---------------------------------------------------------------- review tab
async function loadReviews() {
  const el = $('#reviewList'); el.innerHTML = '<span class="spinner"></span>Loading…';
  const r = await api('/api/reviews');
  if (!r.ok) { el.innerHTML = errorText(r.status, r.data); return; }
  const items = r.data.items || [];
  if (!items.length) { el.innerHTML = '<span class="muted">No pending reviews for ArcVault.</span>'; return; }
  el.innerHTML = items.map(it => `<div class="review-item"><div>
      <b>#${esc(it.review_id)}</b> <span class="sev ${esc(it.severity)}">${esc(it.severity)}</span> <span class="chip">${esc(it.origin_workflow)}</span> <span class="chip">team: ${esc(it.assigned_team || 'n/a')}</span>
      <small class="muted"> ${esc(it.created_at || '')}${it.request_id ? ' · ' + esc(it.request_id) : ''}</small>
      <ul class="reasons">${(it.review_reasons || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul>
      <div class="chips">${(it.escalation_rule_ids || []).map(x => `<span class="chip">${esc(x)}</span>`).join('')}</div></div>
    <div class="controls"><div><select data-dec="${esc(it.review_id)}"><option>APPROVED</option><option>REJECTED</option><option>REASSIGNED</option><option>RESOLVED</option></select>
      <input data-notes="${esc(it.review_id)}" maxlength="2000" placeholder="Reviewer notes (optional)"></div>
      <button class="primary" data-submit="${esc(it.review_id)}">Submit decision</button></div></div>`).join('');
  document.querySelectorAll('[data-submit]').forEach(b => b.addEventListener('click', () => decide(Number(b.dataset.submit), b)));
}
async function decide(id, btn) {
  const out = $('#reviewOut'); btn.disabled = true;
  const decision = $(`[data-dec="${id}"]`).value, notes = $(`[data-notes="${id}"]`).value.trim() || null;
  loading(out, `Submitting ${decision} for review #${id}…`);
  const res = await api('/api/review/decision', { review_id: id, decision, notes });
  btn.disabled = false;
  out.innerHTML = `<div class="card"><div class="card-head"><h2>Decision · review #${esc(id)}</h2></div>${head(res)}
    ${res.ok ? `<div class="escalate none"><b>Recorded by WF-06</b>: ${esc(decision)}</div>` : errorText(res.data.upstream_status || res.status, res.data)}${raw(res.data.response ?? res.data)}</div>`;
  if (res.ok) loadReviews();
}
$('#reviewLoad').addEventListener('click', loadReviews);
document.querySelector('[data-tab=review]').addEventListener('click', () => { if ($('#reviewList').classList.contains('muted')) { $('#reviewList').classList.remove('muted'); loadReviews(); } });
loadSamples();
