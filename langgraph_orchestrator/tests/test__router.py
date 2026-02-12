from orchestrator.router import supervisor_router, post_confidence_router
from orchestrator.policies import DEFAULT_POLICIES


def test_router_goes_to_ingestion_when_missing_extracted_json():
    state = {"pdf_uris": ["x"], "retries": {}}
    assert supervisor_router(state, DEFAULT_POLICIES) == "ingestion"


def test_router_goes_to_hts_when_missing_hts_final():
    state = {"pdf_uris": ["x"], "extracted_json": {"k": "v"}, "retries": {}}
    assert supervisor_router(state, DEFAULT_POLICIES) == "hts"


def test_router_goes_to_human_review_when_compliance_high_after_compliance():
    state = {
        "extracted_json": {"k": "v"},
        "hts_final": {"code": "6109.10.00", "confidence": 0.9},
        "compliance_final": {"gate": "High Risk"},
        "compliance_risk": "high",
        "retries": {},
    }
    assert supervisor_router(state, DEFAULT_POLICIES) == "human_review"


def test_post_confidence_routes_to_human_review_when_flagged():
    state = {"needs_human_review": True, "retries": {}}
    assert post_confidence_router(state, DEFAULT_POLICIES) == "human_review"