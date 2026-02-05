from orchestrator.router import supervisor_router
from orchestrator.policies import DEFAULT_POLICIES

def test_router_goes_to_ingestion_when_missing_extracted_json():
    state = {"pdf_uris": ["x"], "retries": {}}
    assert supervisor_router(state, DEFAULT_POLICIES) == "ingestion"

def test_router_goes_to_hts_when_missing_hts_final():
    state = {"pdf_uris": ["x"], "extracted_json": {"k": "v"}, "retries": {}}
    assert supervisor_router(state, DEFAULT_POLICIES) == "hts"
