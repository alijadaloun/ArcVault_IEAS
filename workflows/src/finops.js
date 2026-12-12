/*
 * ArcVault AI — deterministic AI FinOps report (pure function, no I/O).
 * Embedded in WF-02 and unit-tested through tests/js_cli.js.
 * Source of usage: llm_calls ONLY (ticket metadata is never summed -> no double counting).
 * Costs: ACTUAL (provider-reported), SIMULATED (synthetic scenario rows), UNKNOWN (no cost reported — never treated as 0).
 */
const FINOPS_POLICY = { warning_pct: 80, critical_pct: 90, budget_pct: 100, workflow_share_pct: 50, model_share_pct: 60, failure_rate_pct: 10 };

const num = v => (v === null || v === undefined || v === '' ? 0 : Number(v));
const micro = v => Math.round(num(v) * 1e6);            // integer micro-dollars avoid float drift
const usd = m => Math.round(m / 1e4) / 100;              // micro-dollars -> dollars (2 dp)

function groupBy(rows, key) {
  const g = {};
  for (const r of rows) {
    const k = r[key];
    g[k] = g[k] || { [key]: k, calls: 0, total_tokens: 0, cost_micro: 0 };
    g[k].calls += num(r.calls); g[k].total_tokens += num(r.total_tokens); g[k].cost_micro += micro(r.cost_usd);
  }
  return Object.values(g).map(x => ({ [key]: x[key], calls: x.calls, total_tokens: x.total_tokens, cost_usd: usd(x.cost_micro) }))
    .sort((a, b) => b.cost_usd - a.cost_usd || b.total_tokens - a.total_tokens);
}

/**
 * @param rows   aggregated llm_calls rows: {day, workflow_name, model, cost_type, data_origin, status, calls,
 *               input_tokens, output_tokens, total_tokens, cost_usd, unknown_cost_calls, avg_latency_ms}
 * @param budget {budget_usd} or null
 * @param opts   {company_id, period}
 */
function buildFinopsReport(rows, budget, opts) {
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(opts.period || '')) throw new Error('period must be YYYY-MM');
  rows = (rows || []).filter(r => r && r.calls !== undefined && r.calls !== null);
  const P = FINOPS_POLICY;
  let calls = 0, failed = 0, inTok = 0, outTok = 0, tot = 0, actual = 0, simulated = 0, unknownCalls = 0, simCalls = 0, latSum = 0;
  for (const r of rows) {
    const c = num(r.calls);
    calls += c; inTok += num(r.input_tokens); outTok += num(r.output_tokens); tot += num(r.total_tokens);
    if (r.status !== 'SUCCESS') failed += c;
    if (r.cost_type === 'SIMULATED') { simulated += micro(r.cost_usd); simCalls += c; } else actual += micro(r.cost_usd);
    unknownCalls += num(r.unknown_cost_calls);
    latSum += num(r.avg_latency_ms) * c;
  }
  const spend = actual + simulated;
  const budgetUsd = budget && budget.budget_usd !== undefined && budget.budget_usd !== null ? Number(budget.budget_usd) : null;
  const util = budgetUsd ? Math.round((spend / 1e6 / budgetUsd) * 10000) / 100 : null;
  const status = budgetUsd === null ? 'NO_BUDGET' : util >= P.budget_pct ? 'OVER_BUDGET' : util >= P.critical_pct ? 'CRITICAL'
    : util >= P.warning_pct ? 'WARNING' : 'OK';

  const byModel = groupBy(rows, 'model'), byWorkflow = groupBy(rows, 'workflow_name'), daily = groupBy(rows, 'day')
    .sort((a, b) => String(a.day).localeCompare(String(b.day)));
  const alerts = [], recs = [];
  if (status !== 'OK' && status !== 'NO_BUDGET') {
    alerts.push({ code: 'BUDGET_' + status, severity: status === 'WARNING' ? 'MEDIUM' : 'HIGH',
      message: `AI spend $${usd(spend)} is ${util}% of the $${budgetUsd} budget for ${opts.period}.` });
  }
  const spendUsd = usd(spend);
  const topWf = byWorkflow[0];
  if (spendUsd > 0 && topWf && (topWf.cost_usd / spendUsd) * 100 >= P.workflow_share_pct) {
    alerts.push({ code: 'EXCESSIVE_WORKFLOW_USAGE', severity: 'MEDIUM',
      message: `${topWf.workflow_name} accounts for ${Math.round((topWf.cost_usd / spendUsd) * 100)}% of spend.` });
  }
  const topModel = byModel[0];
  if (spendUsd > 0 && topModel && (topModel.cost_usd / spendUsd) * 100 >= P.model_share_pct) {
    recs.push(`${topModel.model} drives ${Math.round((topModel.cost_usd / spendUsd) * 100)}% of spend: route simple tasks to a smaller model and cap max_tokens.`);
  }
  if (calls >= 5 && (failed / calls) * 100 > P.failure_rate_pct) {
    alerts.push({ code: 'HIGH_FAILURE_RATE', severity: 'MEDIUM', message: `${failed} of ${calls} calls failed.` });
    recs.push('Investigate failing calls (rate limits, invalid output) before they waste spend.');
  }
  if (unknownCalls > 0) recs.push(`${unknownCalls} call(s) have no reported cost: enable usage accounting so spend is not under-reported.`);
  if (status === 'OVER_BUDGET' || status === 'CRITICAL') recs.push('Pause non-critical AI workloads or request a budget change from Corporate Finance.');
  if (!recs.length) recs.push('No action needed: usage is within budget.');

  return {
    report_type: 'FINOPS', company_id: opts.company_id, period: opts.period,
    totals: { calls, failed_calls: failed, simulated_calls: simCalls, input_tokens: inTok, output_tokens: outTok, total_tokens: tot,
      cost_actual_usd: usd(actual), cost_simulated_usd: usd(simulated), unknown_cost_calls: unknownCalls,
      avg_latency_ms: calls ? Math.round(latSum / calls) : null },
    budget: { budget_usd: budgetUsd, spend_usd: spendUsd, utilization_pct: util,
      remaining_usd: budgetUsd === null ? null : Math.round((budgetUsd - spendUsd) * 100) / 100, status },
    by_model: byModel, by_workflow: byWorkflow, daily,
    alerts, alert_required: alerts.some(a => a.severity === 'HIGH'), recommendations: recs,
    data_notes: ['SIMULATED costs come from labelled synthetic scenario rows; live free-model calls cost $0 (ACTUAL).',
      'UNKNOWN cost is reported separately and never counted as $0.'],
  };
}

if (typeof module !== 'undefined' && module.exports) module.exports = { buildFinopsReport, FINOPS_POLICY };
