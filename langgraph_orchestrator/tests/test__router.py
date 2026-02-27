from orchestrator.router import supervisor_router, post_confidence_router
from orchestrator.policies import DEFAULT_POLICIES


def test_supervisor_router_awaiting_human():
    state = {"awaiting_human": True, "human_response": None}
    assert supervisor_router(state, DEFAULT_POLICIES) == "human_review"


def test_supervisor_router_sequence():
    assert supervisor_router({}, DEFAULT_POLICIES) == "ingestion"
    assert supervisor_router({"extracted_json": {}}, DEFAULT_POLICIES) == "hts"
    assert supervisor_router({"extracted_json": {}, "hts_final": {}}, DEFAULT_POLICIES) == "compliance_ingestion"
    assert supervisor_router({"extracted_json": {}, "hts_final": {}, "compliance_payload": {}}, DEFAULT_POLICIES) == "compliance"
    assert supervisor_router(
        {"extracted_json": {}, "hts_final": {}, "compliance_payload": {}, "compliance_final": {}},
        DEFAULT_POLICIES,
    ) == "confidence"


def test_post_confidence_router_to_human_review_when_needed():
    state = {"needs_human_review": True, "human_response": None}
    assert post_confidence_router(state, DEFAULT_POLICIES) == "human_review"


def test_post_confidence_router_finalize_when_human_response_exists():
    state = {"needs_human_review": True, "human_response": {"decision": "approve"}}
    assert post_confidence_router(state, DEFAULT_POLICIES) == "finalize"