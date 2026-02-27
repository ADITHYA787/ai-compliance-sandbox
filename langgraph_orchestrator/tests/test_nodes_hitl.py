from orchestrator.nodes import confidence_gate, human_review
from orchestrator.policies import DEFAULT_POLICIES


def test_confidence_gate_sets_awaiting_human_when_low_confidence():
    state = {
        "doc_quality": {"score": 0.10},
        "hts_final": {"confidence": 0.10},
        "compliance_risk": "low",
    }
    out = confidence_gate(state, DEFAULT_POLICIES)
    assert out["needs_human_review"] is True
    assert out["awaiting_human"] is True
    assert "human_request" in out
    assert "reason" in out["human_request"]


def test_human_review_applies_overrides_on_resume():
    state = {
        "hts_final": {"code": "OLD", "confidence": 0.2, "rationale": "x"},
        "shipment_meta": {"declared_origin": "CN"},
        "human_response": {"decision": "approve", "override_hts_code": "NEW", "override_origin": "VN"},
    }
    out = human_review(state)
    assert out["hts_final"]["code"] == "NEW"
    assert out["shipment_meta"]["declared_origin"] == "VN"
    assert out["awaiting_human"] is False