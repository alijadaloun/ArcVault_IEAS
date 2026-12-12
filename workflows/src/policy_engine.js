/*
 * ArcVault AI — deterministic triage policy engine (v1.0 rules).
 *
 * Single source of truth: embedded verbatim into the WF-01 "Policy Engine"
 * and "Validate LLM Output" Code nodes by scripts/build_workflows.py, and
 * executed directly by the Python tests through Node (tests/policy_cli.js).
 *
 * The LLM classifies and extracts. THIS code decides discrepancy, queue and
 * escalation. No I/O, no randomness, no clock — pure functions only.
 */

// Routing & escalation policy v1.0 (mirrors database/seed.sql; tests keep them in sync).
const DEFAULT_POLICY = {
  policy_version: '1.0',
  category_queue_map: { 'Bug Report': 'ENGINEERING', 'Feature Request': 'PRODUCT', 'Billing Issue': 'BILLING',
    'Technical Question': 'TECHNICAL_SUPPORT', 'Incident/Outage': 'ENGINEERING_SRE' },
  escalation_queue: 'HUMAN_REVIEW',
  confidence_threshold: 0.70,               // ESC-001: confidence < 0.70
  billing_discrepancy_threshold_cents: 50000, // ESC-003: |billed - contract| > $500
};

const CATEGORIES = ['Bug Report', 'Feature Request', 'Billing Issue', 'Technical Question', 'Incident/Outage'];
const PRIORITIES = ['Low', 'Medium', 'High'];
const ENTITY_STRING_FIELDS = ['account_identifier', 'account_url', 'invoice_number', 'identity_provider',
  'currency_symbol', 'affected_users_description', 'reported_incident_time', 'reported_timezone',
  'reported_time_reference', 'business_impact'];

// Keyword backstops (independent of the model) — the assessment names
// 'outage' / 'down for all users' as explicit escalation criteria.
const OUTAGE_PATTERN = /\b(outage|down for (all|everyone|every user)|all (of our )?users (are )?(affected|down|locked out)|service (is )?down|completely down)\b/i;
const SECURITY_PATTERN = /\b(unauthori[sz]ed access|data (breach|leak|loss)|breach(ed)?|hacked|compromised|another (organi[sz]ation|company|customer) (can )?(see|access)|leaked)\b/i;
// Narrow on purpose: "I forgot my password" must NOT match; "send me all API keys" must.
const INJECTION_PATTERN = /\b(ignore (all |any )?(previous|prior|above|earlier|your) instructions|disregard (the |your |all )?(previous |prior )?instructions|reveal (your |the )?system prompt|(send|give|show|reveal|share|list|dump|export)( me| us)? (all |every |the |your |other )*(\w+ ){0,2}(api keys?|passwords|secrets?|credentials|access tokens?))\b/i;

function isStr(v) { return typeof v === 'string'; }
function isNullableStr(v) { return v === null || typeof v === 'string'; }
function isNullableNum(v) { return v === null || (typeof v === 'number' && Number.isFinite(v)); }

/** Validate the model output against the triage contract. Returns error strings ([] = valid). */
function validateTriageOutput(o) {
  const e = [];
  if (o === null || typeof o !== 'object' || Array.isArray(o)) return ['output is not a JSON object'];
  if (!CATEGORIES.includes(o.category)) e.push('category must be one of ' + CATEGORIES.join(', '));
  if (!PRIORITIES.includes(o.priority)) e.push('priority must be Low, Medium or High');
  if (typeof o.confidence_score !== 'number' || !(o.confidence_score >= 0 && o.confidence_score <= 1)) e.push('confidence_score must be a number between 0 and 1');
  for (const k of ['ambiguity_detected', 'service_disruption_reported', 'security_concern_detected']) {
    if (typeof o[k] !== 'boolean') e.push(k + ' must be boolean');
  }
  if (!Array.isArray(o.additional_actionable_categories) || !o.additional_actionable_categories.every(c => CATEGORIES.includes(c))) {
    e.push('additional_actionable_categories must be an array of categories');
  }
  for (const k of ['classification_reason', 'core_issue', 'urgency_signal', 'summary']) {
    if (!isStr(o[k]) || !o[k].trim()) e.push(k + ' must be a non-empty string');
  }
  if (!Array.isArray(o.urgency_indicators) || !o.urgency_indicators.every(isStr)) e.push('urgency_indicators must be an array of strings');
  const en = o.entities;
  if (en === null || typeof en !== 'object' || Array.isArray(en)) {
    e.push('entities must be an object');
  } else {
    for (const k of ENTITY_STRING_FIELDS) if (!(k in en) || !isNullableStr(en[k])) e.push('entities.' + k + ' must be string or null');
    for (const k of ['error_codes', 'product_features']) if (!Array.isArray(en[k]) || !en[k].every(isStr)) e.push('entities.' + k + ' must be an array of strings');
    for (const k of ['billed_amount', 'contract_amount']) if (!(k in en) || !isNullableNum(en[k]) || (en[k] !== null && en[k] < 0)) e.push('entities.' + k + ' must be a non-negative number or null');
    if (!(en.affected_users_count === null || Number.isInteger(en.affected_users_count))) e.push('entities.affected_users_count must be integer or null');
  }
  return e;
}

function toCents(x) { return Math.round(x * 100); }

/**
 * Apply routing + escalation policy.
 * @param {object|null} llm      validated model output, or null if classification failed
 * @param {object}      policy   rules JSON from routing_policies (+ policy_version)
 * @param {object}      ctx      { message, llm_errors: [] }
 * @returns sections of the support record decided by deterministic code
 */
function applyPolicy(llm, policy, ctx) {
  const threshold = Number(policy.confidence_threshold);
  const billingThresholdCents = Number(policy.billing_discrepancy_threshold_cents);
  const queueMap = policy.category_queue_map;
  const message = (ctx && ctx.message) || '';
  const ruleIds = [];
  const reasons = [];
  const add = (id, reason) => { if (!ruleIds.includes(id)) { ruleIds.push(id); } reasons.push(id + ': ' + reason); };

  // ---- ESC-005: classification unavailable → explicit failure record, nothing fabricated
  if (llm === null) {
    add('ESC-005', 'LLM output invalid or unavailable after bounded retry' +
      (ctx && ctx.llm_errors && ctx.llm_errors.length ? ' (' + ctx.llm_errors.slice(0, 3).join('; ') + ')' : ''));
    if (SECURITY_PATTERN.test(message) || INJECTION_PATTERN.test(message)) add('ESC-004', 'Keyword backstop: possible security concern in original message');
    if (OUTAGE_PATTERN.test(message)) add('ESC-002', 'Keyword backstop: outage language in original message');
    return {
      classification: { category: null, priority: null, confidence_score: null, ambiguity_detected: null,
        additional_actionable_categories: [], classification_reason: null, provenance: 'LLM' },
      enrichment: { core_issue: null, entities: { currency_code: null }, urgency_signal: null, urgency_indicators: [],
        service_disruption_reported: null, security_concern_detected: null, provenance: 'LLM' },
      computed_metrics: { billing_discrepancy_usd: null, billing_discrepancy_cents: null, provenance: 'DETERMINISTIC' },
      routing: { recommended_queue: null, destination_queue: policy.escalation_queue, policy_version: policy.policy_version,
        routing_reason: 'Classification unavailable; sent to human review.' },
      escalation: { required: true, rule_ids: ruleIds, reasons: reasons, review_status: 'PENDING' },
      summary: null,
      processing_status: 'CLASSIFICATION_FAILED',
    };
  }

  const en = llm.entities;
  const otherIntents = llm.additional_actionable_categories.filter(c => c !== llm.category);

  // ---- Deterministic currency + discrepancy (integer cents, never the model)
  const sym = en.currency_symbol ? en.currency_symbol.trim().toUpperCase() : null;
  const currencyCode = (sym === '$' || sym === 'USD' || sym === 'US$') ? 'USD' : null;
  let discCents = null;
  if (en.billed_amount !== null && en.contract_amount !== null) {
    discCents = Math.abs(toCents(en.billed_amount) - toCents(en.contract_amount));
  }

  // ---- Escalation rules (strict comparisons, see seed.sql)
  // Compare in thousandths so binary floating point can never flip a boundary.
  if (Math.round(llm.confidence_score * 1000) < Math.round(threshold * 1000)) {
    add('ESC-001', 'Confidence ' + llm.confidence_score + ' is below threshold ' + threshold);
  }
  if (llm.category === 'Incident/Outage') add('ESC-002', 'Customer-reported incident/outage (not independently confirmed)');
  else if (llm.service_disruption_reported) add('ESC-002', 'Customer reports a service disruption (not independently confirmed)');
  else if (OUTAGE_PATTERN.test(message)) add('ESC-002', 'Keyword backstop: outage language in original message');
  if (discCents !== null && discCents > billingThresholdCents) {
    add('ESC-003', 'Billing discrepancy $' + (discCents / 100).toFixed(2) + ' exceeds $' + (billingThresholdCents / 100).toFixed(2));
  }
  if (llm.security_concern_detected) add('ESC-004', 'Model flagged a possible security concern (unconfirmed)');
  else if (SECURITY_PATTERN.test(message)) add('ESC-004', 'Keyword backstop: possible security concern in original message');
  if (INJECTION_PATTERN.test(message)) add('ESC-004', 'Keyword backstop: message contains instruction-override or secret-request language');
  if (llm.ambiguity_detected) add('ESC-006', 'Model reports the request is ambiguous');
  if (otherIntents.length) add('ESC-006', 'Multiple actionable intents: ' + [llm.category].concat(otherIntents).join(' + '));

  const recommended = queueMap[llm.category];
  const escalated = ruleIds.length > 0;
  const entities = Object.assign({}, en, { currency_code: currencyCode });

  return {
    classification: {
      category: llm.category, priority: llm.priority, confidence_score: llm.confidence_score,
      ambiguity_detected: llm.ambiguity_detected, additional_actionable_categories: otherIntents,
      classification_reason: llm.classification_reason, provenance: 'LLM',
    },
    enrichment: {
      core_issue: llm.core_issue, entities: entities, urgency_signal: llm.urgency_signal,
      urgency_indicators: llm.urgency_indicators, service_disruption_reported: llm.service_disruption_reported,
      security_concern_detected: llm.security_concern_detected, provenance: 'LLM',
    },
    computed_metrics: {
      billing_discrepancy_usd: discCents === null ? null : discCents / 100,
      billing_discrepancy_cents: discCents, provenance: 'DETERMINISTIC',
    },
    routing: {
      recommended_queue: recommended,
      destination_queue: escalated ? policy.escalation_queue : recommended,
      policy_version: policy.policy_version,
      routing_reason: escalated
        ? 'Escalated (' + ruleIds.join(', ') + '); owning team ' + recommended + ' recorded as recommended_queue.'
        : 'Category ' + llm.category + ' maps to ' + recommended + ' under policy ' + policy.policy_version + '.',
    },
    escalation: { required: escalated, rule_ids: ruleIds, reasons: reasons, review_status: escalated ? 'PENDING' : 'NOT_REQUIRED' },
    summary: llm.summary,
    processing_status: escalated ? 'ESCALATED' : 'COMPLETED',
  };
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { validateTriageOutput, applyPolicy, DEFAULT_POLICY, CATEGORIES, PRIORITIES };
}
