import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from arcvault_common import policy_engine, seed_policy  # noqa: E402

BASE_LLM = {
    "category": "Technical Question", "priority": "Low", "confidence_score": 0.9,
    "ambiguity_detected": False, "additional_actionable_categories": [],
    "service_disruption_reported": False, "security_concern_detected": False,
    "classification_reason": "mock", "core_issue": "mock issue", "urgency_signal": "none",
    "urgency_indicators": [], "summary": "Mock summary.",
    "entities": {
        "account_identifier": None, "account_url": None, "invoice_number": None, "error_codes": [],
        "product_features": [], "identity_provider": None, "billed_amount": None, "contract_amount": None,
        "currency_symbol": None, "affected_users_count": None, "affected_users_description": None,
        "reported_incident_time": None, "reported_timezone": None, "reported_time_reference": None,
        "business_impact": None,
    },
}


@pytest.fixture
def llm():
    """Factory: mocked, schema-valid model output with overrides (entities merged)."""
    def make(entities=None, **kw):
        o = copy.deepcopy(BASE_LLM)
        o.update(kw)
        o["entities"].update(entities or {})
        return o
    return make


@pytest.fixture
def apply():
    def run(llm_output, message="mock message", errors=None):
        return policy_engine({"op": "apply", "llm": llm_output, "policy": seed_policy(),
                              "ctx": {"message": message, "llm_errors": errors or []}})
    return run
