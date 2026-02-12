from orchestrator.nodes import confidence_gate
from orchestrator.policies import DEFAULT_POLICIES


def test_confidence_gate_sets_score():
    state = {
        "doc_quality": {"score": 0.8},
        "hts_final": {"confidence": 0.7},
        "compliance_risk": "low",
    }
    out = confidence_gate(state, DEFAULT_POLICIES)
    assert "confidence" in out
    assert 0.0 <= out["confidence"] <= 1.0