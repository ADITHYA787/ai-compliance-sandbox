from orchestrator.policies import DEFAULT_POLICIES, requires_human_review


def test_requires_human_review_high_compliance_risk():
    state = {"compliance_risk": "high", "confidence": 0.9, "risk_score": 0.1}
    needs, reason = requires_human_review(state, DEFAULT_POLICIES)
    assert needs is True
    assert "High compliance risk" in reason


def test_requires_human_review_low_confidence():
    state = {"compliance_risk": "low", "confidence": 0.10, "risk_score": 0.1}
    needs, reason = requires_human_review(state, DEFAULT_POLICIES)
    assert needs is True
    assert "Confidence" in reason


def test_requires_human_review_low_risk_high_confidence():
    state = {"compliance_risk": "low", "confidence": 0.95, "risk_score": 0.1}
    needs, reason = requires_human_review(state, DEFAULT_POLICIES)
    assert needs is False
    assert reason == ""