from __future__ import annotations

from .state import OrchestratorState, Route
from .policies import OrchestratorPolicies, DEFAULT_POLICIES


def _get_retry(state: OrchestratorState, key: str) -> int:
    return state.get("retries", {}).get(key, 0)


def _exceeded(state: OrchestratorState, key: str, policies: OrchestratorPolicies) -> bool:
    return _get_retry(state, key) >= policies.max_retries.get(key, 0)


def supervisor_router(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> Route:
    """
    Entry routing:
      ingestion -> hts -> compliance_ingestion -> compliance -> confidence
    plus HITL override:
      if awaiting_human and no response -> human_review
    """
    if state.get("awaiting_human") and not state.get("human_response"):
        return "human_review"

    if "extracted_json" not in state:
        return "ingestion"

    if "hts_final" not in state:
        return "hts"

    if "compliance_payload" not in state:
        return "compliance_ingestion"

    if "compliance_final" not in state:
        return "compliance"

    return "confidence"


def post_confidence_router(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> Route:
    """
    After scoring:
      - if needs HITL -> human_review
      - else if human responded -> finalize
      - else if confident -> finalize
      - else corrective retries -> ingestion/hts then human_review
    """
    if state.get("needs_human_review") and not state.get("human_response"):
        return "human_review"

    if state.get("human_response"):
        return "finalize"

    conf = float(state.get("confidence", 0.0))
    if conf >= policies.min_confidence_to_approve:
        return "finalize"

    doc_score = float(state.get("doc_quality", {}).get("score", 0.0))
    hts_conf = float(state.get("hts_final", {}).get("confidence", 0.0))

    if doc_score < policies.min_doc_quality_score and not _exceeded(state, "ingestion", policies):
        return "ingestion"

    if hts_conf < policies.min_hts_confidence and not _exceeded(state, "hts", policies):
        return "hts"

    if "compliance_payload" not in state and not _exceeded(state, "compliance_ingestion", policies):
        return "compliance_ingestion"

    return "human_review"