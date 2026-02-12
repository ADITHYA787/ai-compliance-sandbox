from __future__ import annotations

from .state import OrchestratorState, Route
from .policies import OrchestratorPolicies, DEFAULT_POLICIES


def _get_retry(state: OrchestratorState, key: str) -> int:
    return state.get("retries", {}).get(key, 0)


def _exceeded(state: OrchestratorState, key: str, policies: OrchestratorPolicies) -> bool:
    return _get_retry(state, key) >= policies.max_retries[key]


def supervisor_router(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> Route:
    """
    Deterministic routing rules (v1).
    """
    # Always escalate to HITL if compliance risk is high (once compliance has run)
    if state.get("compliance_risk") == "high" and "compliance_final" in state:
        return "human_review"

    # Missing core outputs -> run respective agent
    if "extracted_json" not in state:
        return "ingestion"
    if "hts_final" not in state:
        return "hts"
    if "compliance_final" not in state:
        return "compliance"

    # All present -> run confidence gate
    return "confidence"


def post_confidence_router(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> Route:
    """
    After confidence gate decides if we finalize or attempt correction.
    """
    # if needs human review -> HITL
    if state.get("needs_human_review"):
        return "human_review"

    conf = float(state.get("confidence", 0.0))

    # Good enough -> finalize
    if conf >= policies.min_confidence_to_approve:
        return "finalize"

    # Otherwise: target correction based on which component is weak
    doc_score = float(state.get("doc_quality", {}).get("score", 0.0))
    hts_conf = float(state.get("hts_final", {}).get("confidence", 0.0))

    if doc_score < policies.min_doc_quality_score and not _exceeded(state, "ingestion", policies):
        return "ingestion"

    if hts_conf < policies.min_hts_confidence and not _exceeded(state, "hts", policies):
        return "hts"

    # If we can’t improve automatically, escalate
    return "human_review"