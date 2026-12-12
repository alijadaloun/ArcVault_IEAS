"""Deterministic financial calculations (same JS as WF-03), using the seeded synthetic data."""
from test_finops import js

T = lambda p, k, c, a: {"period": p, "kind": k, "category": c, "amount_usd": a}  # noqa: E731
ARC = [T("2026-11", "REVENUE", "Subscriptions", "435000.00"), T("2026-11", "REVENUE", "Services", "55000.00"),
       T("2026-11", "EXPENSE", "Payroll", "252000.00"), T("2026-11", "EXPENSE", "Cloud", "52000.00"),
       T("2026-11", "EXPENSE", "Sales & Marketing", "72000.00"),
       T("2026-12", "REVENUE", "Subscriptions", "440000.00"), T("2026-12", "REVENUE", "Services", "48000.00"),
       T("2026-12", "EXPENSE", "Payroll", "255000.00"), T("2026-12", "EXPENSE", "Cloud", "88400.00"),
       T("2026-12", "EXPENSE", "Sales & Marketing", "71000.00")]
BUD = [{"category": "Payroll", "budget_usd": "260000.00"}, {"category": "Cloud", "budget_usd": "60000.00"},
       {"category": "Sales & Marketing", "budget_usd": "75000.00"}]
INV = [{"invoice_no": "INV-9002", "customer": "Globex", "amount_usd": "18500.00", "issued_on": "2026-11-01", "due_on": "2026-11-30", "paid_on": None},
       {"invoice_no": "INV-9003", "customer": "Initech", "amount_usd": "32000.00", "issued_on": "2026-11-15", "due_on": "2026-12-15", "paid_on": None},
       {"invoice_no": "INV-9004", "customer": "Umbrella", "amount_usd": "12000.00", "issued_on": "2026-12-01", "due_on": "2026-12-31", "paid_on": None}]


def report():
    return js("buildFinanceReport", ARC, BUD, INV, {"company_id": "ARCVAULT", "period": "2026-12", "as_of": "2026-12-12"},
              module="finance")["result"]


def test_pnl_and_margin():
    r = report()
    assert r["current"] == {"revenue_usd": 488000, "expenses_usd": 414400, "profit_usd": 73600, "profit_margin_pct": 15.08}
    assert r["previous"] == {"revenue_usd": 490000, "expenses_usd": 376000, "profit_usd": 114000, "profit_margin_pct": 23.27}
    assert r["change_pct"] == {"revenue": -0.41, "expenses": 10.21, "profit": -35.44}


def test_anomalies_and_budget():
    r = report()
    codes = {(a["code"], a.get("category"), a["severity"]) for a in r["anomalies"]}
    assert ("EXPENSE_SPIKE", "Cloud", "HIGH") in codes            # 52,000 -> 88,400 = +70%
    assert ("BUDGET_OVERRUN", "Cloud", "HIGH") in codes           # 88,400 vs 60,000 = +47.33%
    assert ("OVERDUE_INVOICES", None, "MEDIUM") in codes
    assert r["escalation_required"] is True
    cloud = next(b for b in r["budget_vs_actual"] if b["category"] == "Cloud")
    assert cloud == {"category": "Cloud", "budget_usd": 60000, "actual_usd": 88400, "variance_usd": 28400, "variance_pct": 47.33, "status": "OVER"}


def test_invoices():
    o = report()["outstanding_invoices"]
    assert (o["count"], o["total_usd"], o["overdue_count"], o["overdue_usd"]) == (3, 62500, 1, 18500)
    assert o["items"][0] == {"invoice_no": "INV-9002", "customer": "Globex", "amount_usd": 18500, "due_on": "2026-11-30", "days_overdue": 12}


def test_no_data_and_prev_period():
    r = js("buildFinanceReport", [], [], [], {"company_id": "X", "period": "2025-01", "as_of": "2025-01-31"}, module="finance")["result"]
    assert r["data_available"] is False and r["escalation_required"] is False
    assert js("prevPeriod", "2026-01", module="finance")["result"] == "2025-12"
