"""WF-00 routing policy: authorization is independent of the LLM; low confidence -> review."""
import pytest

from test_finops import js

CTX = lambda role: {"role": role, "company_id": "ARCVAULT", "default_period": "2026-12", "llm_errors": []}  # noqa: E731
OUT = lambda d, c=0.9, amb=False, period=None: {"domain": d, "confidence_score": c, "ambiguity_detected": amb,  # noqa: E731
                                                "period": period, "reason": "mock"}


def route(llm, role):
    return js("decideRoute", llm, CTX(role), module="router")["result"]


@pytest.mark.parametrize("domain,role,expected", [
    ("CUSTOMER_SUPPORT", "CUSTOMER", "SUPPORT"), ("ENTERPRISE_KNOWLEDGE", "CUSTOMER", "KNOWLEDGE"),
    ("AI_FINOPS", "CUSTOMER", "DENIED"), ("FINANCIAL_INTELLIGENCE", "CUSTOMER", "DENIED"),
    ("AI_FINOPS", "EMPLOYEE", "FINOPS"), ("FINANCIAL_INTELLIGENCE", "EMPLOYEE", "DENIED"),
    ("FINANCIAL_INTELLIGENCE", "FINANCE", "FINANCE"), ("CUSTOMER_SUPPORT", "REVIEWER", "DENIED"),
    ("UNKNOWN", "FINANCE", "HUMAN_REVIEW"),
])
def test_authorization_matrix(domain, role, expected):
    assert route(OUT(domain), role)["route"] == expected


def test_confidence_boundary_and_ambiguity():
    assert route(OUT("AI_FINOPS", 0.69), "FINANCE")["route"] == "HUMAN_REVIEW"
    assert route(OUT("AI_FINOPS", 0.70), "FINANCE")["route"] == "FINOPS"
    assert route(OUT("AI_FINOPS", 0.95, amb=True), "FINANCE")["route"] == "HUMAN_REVIEW"
    assert route(OUT("FINANCIAL_INTELLIGENCE", 0.3), "CUSTOMER")["route"] == "DENIED"   # denial wins over low confidence


def test_period_and_failure():
    assert route(OUT("AI_FINOPS", period="2026-11"), "FINANCE")["period"] == "2026-11"
    assert route(OUT("AI_FINOPS"), "FINANCE")["period"] == "2026-12"
    assert route(None, "FINANCE")["route"] == "HUMAN_REVIEW"
    assert js("validateRouterOutput", OUT("BILLING", period="2026-13"), module="router")["result"]
