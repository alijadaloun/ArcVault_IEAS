/*
 * ArcVault AI — WF-00 deterministic routing policy (pure). Embedded in WF-00; unit-tested.
 * The LLM only proposes a domain. Authorization (by authenticated role) and the confidence
 * fallback are decided here, independently of the model.
 */
const DOMAINS = ['CUSTOMER_SUPPORT', 'AI_FINOPS', 'FINANCIAL_INTELLIGENCE', 'ENTERPRISE_KNOWLEDGE', 'UNKNOWN'];
const ROUTER_POLICY = {
  confidence_threshold: 0.70,
  // Which roles may use which domain (company context always comes from the token).
  allowed: {
    CUSTOMER: ['CUSTOMER_SUPPORT', 'ENTERPRISE_KNOWLEDGE'],
    EMPLOYEE: ['CUSTOMER_SUPPORT', 'ENTERPRISE_KNOWLEDGE', 'AI_FINOPS'],
    FINANCE: ['CUSTOMER_SUPPORT', 'ENTERPRISE_KNOWLEDGE', 'AI_FINOPS', 'FINANCIAL_INTELLIGENCE'],
    REVIEWER: [],
  },
  route_for: { CUSTOMER_SUPPORT: 'SUPPORT', AI_FINOPS: 'FINOPS', FINANCIAL_INTELLIGENCE: 'FINANCE', ENTERPRISE_KNOWLEDGE: 'KNOWLEDGE' },
};

function validateRouterOutput(o) {
  const e = [];
  if (!o || typeof o !== 'object' || Array.isArray(o)) return ['output is not a JSON object'];
  if (!DOMAINS.includes(o.domain)) e.push('domain must be one of ' + DOMAINS.join(', '));
  if (typeof o.confidence_score !== 'number' || !(o.confidence_score >= 0 && o.confidence_score <= 1)) e.push('confidence_score must be 0..1');
  if (typeof o.ambiguity_detected !== 'boolean') e.push('ambiguity_detected must be boolean');
  if (!(o.period === null || (typeof o.period === 'string' && /^\d{4}-(0[1-9]|1[0-2])$/.test(o.period)))) e.push('period must be YYYY-MM or null');
  if (typeof o.reason !== 'string' || !o.reason.trim()) e.push('reason must be a non-empty string');
  return e;
}

/**
 * @param llm   validated router output or null (failed)
 * @param ctx   {role, company_id, default_period, llm_errors}
 * @returns {route: SUPPORT|FINOPS|FINANCE|KNOWLEDGE|HUMAN_REVIEW|DENIED, domain, period, reasons[]}
 */
function decideRoute(llm, ctx) {
  const P = ROUTER_POLICY;
  if (llm === null) {
    return { route: 'HUMAN_REVIEW', domain: null, period: ctx.default_period,
             reasons: ['Domain classification unavailable: ' + (ctx.llm_errors || []).slice(0, 2).join('; ')] };
  }
  const period = llm.period || ctx.default_period;
  if (llm.domain === 'UNKNOWN') return { route: 'HUMAN_REVIEW', domain: llm.domain, period, reasons: ['Unsupported or unclear request'] };
  // Authorization BEFORE confidence: a forbidden domain is denied even if the model is unsure.
  const allowed = P.allowed[ctx.role] || [];
  if (!allowed.includes(llm.domain)) {
    return { route: 'DENIED', domain: llm.domain, period, reasons: [`Role ${ctx.role} is not authorized for ${llm.domain}`] };
  }
  const reasons = [];
  if (Math.round(llm.confidence_score * 1000) < Math.round(P.confidence_threshold * 1000)) reasons.push(`Low confidence ${llm.confidence_score}`);
  if (llm.ambiguity_detected) reasons.push('Ambiguous request');
  if (reasons.length) return { route: 'HUMAN_REVIEW', domain: llm.domain, period, reasons };
  return { route: P.route_for[llm.domain], domain: llm.domain, period, reasons: [] };
}

if (typeof module !== 'undefined' && module.exports) module.exports = { validateRouterOutput, decideRoute, ROUTER_POLICY, DOMAINS };
