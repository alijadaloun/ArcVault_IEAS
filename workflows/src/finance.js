/*
 * ArcVault AI — deterministic financial report (pure function, integer cents). Embedded in WF-03; unit-tested.
 * All inputs come from fixed, parameterized SQL. The LLM never calculates or generates SQL.
 */
const FINANCE_POLICY = { expense_spike_pct: 25, expense_spike_min_usd: 10000, high_spike_pct: 50,
                         budget_overrun_pct: 10, high_overrun_pct: 25, revenue_drop_pct: 10 };

const cents = v => Math.round(Number(v || 0) * 100);
const usd = c => c / 100;
const pct = (a, b) => (b === 0 ? null : Math.round(((a - b) / Math.abs(b)) * 10000) / 100);
const day = d => String(d instanceof Date ? d.toISOString() : d).slice(0, 10);

function prevPeriod(p) {
  const [y, m] = p.split('-').map(Number);
  return m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, '0')}`;
}

function pnl(txns, period) {
  const rows = txns.filter(t => t.period === period);
  const rev = rows.filter(t => t.kind === 'REVENUE').reduce((a, t) => a + cents(t.amount_usd), 0);
  const exp = rows.filter(t => t.kind === 'EXPENSE').reduce((a, t) => a + cents(t.amount_usd), 0);
  const byCat = {};
  for (const t of rows.filter(t => t.kind === 'EXPENSE')) byCat[t.category] = (byCat[t.category] || 0) + cents(t.amount_usd);
  return { rev, exp, profit: rev - exp, byCat, hasData: rows.length > 0 };
}

/**
 * @param txns     [{period, kind, category, amount_usd}] for period and previous period
 * @param budgets  [{category, budget_usd}] for period
 * @param invoices [{invoice_no, customer, amount_usd, issued_on, due_on, paid_on}] unpaid only
 * @param opts     {company_id, period, as_of: 'YYYY-MM-DD'}
 */
function buildFinanceReport(txns, budgets, invoices, opts) {
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(opts.period || '')) throw new Error('period must be YYYY-MM');
  txns = (txns || []).filter(t => t && t.period); budgets = (budgets || []).filter(b => b && b.category);
  invoices = (invoices || []).filter(i => i && i.invoice_no);
  const P = FINANCE_POLICY, prev = prevPeriod(opts.period);
  const cur = pnl(txns, opts.period), old = pnl(txns, prev);
  const margin = c => (c.rev === 0 ? null : Math.round((c.profit / c.rev) * 10000) / 100);
  const anomalies = [];

  if (!cur.hasData) {
    return { report_type: 'FINANCE', company_id: opts.company_id, period: opts.period, data_available: false,
             anomalies: [], escalation_required: false, note: 'No financial data recorded for this period.' };
  }
  // Period-over-period expense spikes per category
  for (const [cat, c] of Object.entries(cur.byCat)) {
    const o = old.byCat[cat];
    if (o === undefined) continue;
    const ch = pct(c, o);
    if (ch !== null && ch > P.expense_spike_pct && c - o > cents(P.expense_spike_min_usd)) {
      anomalies.push({ code: 'EXPENSE_SPIKE', category: cat, severity: ch > P.high_spike_pct ? 'HIGH' : 'MEDIUM',
        message: `${cat} expense rose ${ch}% vs ${prev} ($${usd(o)} -> $${usd(c)}).` });
    }
  }
  // Budget vs actual
  const budgetLines = budgets.map(b => {
    const actual = cur.byCat[b.category] || 0, budget = cents(b.budget_usd), variance = actual - budget;
    const vp = pct(actual, budget);
    if (vp !== null && vp > P.budget_overrun_pct) {
      anomalies.push({ code: 'BUDGET_OVERRUN', category: b.category, severity: vp > P.high_overrun_pct ? 'HIGH' : 'MEDIUM',
        message: `${b.category} is ${vp}% over budget ($${usd(actual)} vs $${usd(budget)}).` });
    }
    return { category: b.category, budget_usd: usd(budget), actual_usd: usd(actual), variance_usd: usd(variance), variance_pct: vp,
             status: variance > 0 ? 'OVER' : 'WITHIN' };
  });
  // Revenue decline
  const revCh = old.hasData ? pct(cur.rev, old.rev) : null;
  if (revCh !== null && revCh < -P.revenue_drop_pct) {
    anomalies.push({ code: 'REVENUE_DECLINE', severity: 'HIGH', message: `Revenue fell ${revCh}% vs ${prev}.` });
  }
  // Outstanding invoices
  const asOf = opts.as_of;
  const open = invoices.map(i => {
    const overdueDays = Math.floor((Date.parse(asOf) - Date.parse(day(i.due_on))) / 86400000);
    return { invoice_no: i.invoice_no, customer: i.customer, amount_usd: usd(cents(i.amount_usd)), due_on: day(i.due_on),
             days_overdue: overdueDays > 0 ? overdueDays : 0 };
  }).sort((a, b) => b.days_overdue - a.days_overdue);
  const overdue = open.filter(i => i.days_overdue > 0);
  if (overdue.length) {
    anomalies.push({ code: 'OVERDUE_INVOICES', severity: 'MEDIUM',
      message: `${overdue.length} invoice(s) overdue, $${usd(overdue.reduce((a, i) => a + cents(i.amount_usd), 0))} total.` });
  }

  return {
    report_type: 'FINANCE', company_id: opts.company_id, period: opts.period, previous_period: prev, as_of: asOf, data_available: true,
    current: { revenue_usd: usd(cur.rev), expenses_usd: usd(cur.exp), profit_usd: usd(cur.profit), profit_margin_pct: margin(cur) },
    previous: old.hasData ? { revenue_usd: usd(old.rev), expenses_usd: usd(old.exp), profit_usd: usd(old.profit), profit_margin_pct: margin(old) } : null,
    change_pct: old.hasData ? { revenue: revCh, expenses: pct(cur.exp, old.exp), profit: pct(cur.profit, old.profit) } : null,
    expenses_by_category: Object.entries(cur.byCat).map(([category, c]) => ({ category, amount_usd: usd(c) })),
    budget_vs_actual: budgetLines,
    outstanding_invoices: { count: open.length, total_usd: usd(open.reduce((a, i) => a + cents(i.amount_usd), 0)),
                            overdue_count: overdue.length, overdue_usd: usd(overdue.reduce((a, i) => a + cents(i.amount_usd), 0)), items: open },
    anomalies, escalation_required: anomalies.some(a => a.severity === 'HIGH'),
    data_notes: ['All figures are synthetic (fictional company) and calculated deterministically in code.'],
  };
}

if (typeof module !== 'undefined' && module.exports) module.exports = { buildFinanceReport, prevPeriod, FINANCE_POLICY };
