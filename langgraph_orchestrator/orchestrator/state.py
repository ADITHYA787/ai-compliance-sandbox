from __future__ import annotations

from typing import Any, Dict, List, Literal, TypedDict


Risk = Literal["low", "medium", "high"]
Decision = Literal["approve", "needs_review", "reject"]
Route = Literal["ingestion", "hts", "compliance", "confidence", "human_review", "finalize"]


class ToolCall(TypedDict, total=False):
    tool: str
    method: str
    request_id: str
    timestamp: str
    status: Literal["ok", "error"]
    meta: Dict[str, Any]


class OrchestratorState(TypedDict, total=False):
    # Inputs
    pdf_uris: List[str]
    shipment_meta: Dict[str, Any]

    # Ingestion outputs
    extracted_json: Dict[str, Any]
    doc_quality: Dict[str, Any]  # e.g., {"score": 0.0-1.0, "missing_fields": [...]}

    # HTS outputs
    hts_candidates: List[Dict[str, Any]]  # each: {"code":..., "score":..., "evidence_refs":[...]}
    hts_final: Dict[str, Any]            # {"code":..., "confidence":..., "rationale":..., "evidence_refs":[...]}

    # Compliance outputs
    compliance_findings: List[Dict[str, Any]]
    compliance_risk: Risk
    compliance_final: Dict[str, Any]

    # Orchestration controls
    route: Route
    confidence: float
    needs_human_review: bool

    # HITL (Human-in-the-loop)
    human_review_required: bool
    human_review_status: Literal["pending", "approved", "rejected", "corrected"]
    human_notes: str
    human_overrides: Dict[str, Any]

    retries: Dict[str, int]  # {"ingestion":0,"hts":0,"compliance":0}
    errors: List[Dict[str, Any]]

    # Audit
    tool_calls: List[ToolCall]

    # Output
    final_decision: Decision
    final_bundle: Dict[str, Any]