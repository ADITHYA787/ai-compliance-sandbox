from __future__ import annotations

from typing import Any, Dict, List, Literal, TypedDict


Risk = Literal["low", "medium", "high"]
Decision = Literal["approve", "needs_review", "reject"]
Route = Literal[
    "ingestion",
    "hts",
    "compliance_ingestion",
    "compliance",
    "confidence",
    "human_review",
    "finalize",
]


class ToolCall(TypedDict, total=False):
    tool: str
    method: str
    timestamp: str
    status: Literal["ok", "error"]
    meta: Dict[str, Any]


class HumanRequest(TypedDict, total=False):
    reason: str
    question: str
    suggested_action: str
    context: Dict[str, Any]


class HumanResponse(TypedDict, total=False):
    decision: Decision
    notes: str
    override_hts_code: str
    override_origin: str


class OrchestratorState(TypedDict, total=False):
    # Identity/sessioning
    user_id: str
    thread_id: str  # REQUIRED for checkpointing (configurable.thread_id)

    # Minimal UI inputs (optional)
    product_name: str
    product_description: str

    # Inputs
    pdf_uris: List[str]
    shipment_meta: Dict[str, Any]

    # Ingestion outputs (stub for now)
    extracted_json: Dict[str, Any]
    doc_quality: Dict[str, Any]  # {"score": 0..1, "missing_fields": [...]}

    # HTS outputs (stub for now)
    hts_candidates: List[Dict[str, Any]]
    hts_final: Dict[str, Any]  # {"code":..., "confidence":..., "rationale":...}

    # Compliance ingestion payload for MCP tools (IMPORTANT)
    compliance_payload: Dict[str, Any]  # {"product": {...}, "materials": [...], "processes": [...]}

    # Compliance outputs
    compliance_findings: List[Dict[str, Any]]
    compliance_risk: Risk
    compliance_final: Dict[str, Any]

    # Controls / scoring
    route: Route
    confidence: float
    risk_score: float
    needs_human_review: bool
    awaiting_human: bool

    # HITL payloads
    human_request: HumanRequest
    human_response: HumanResponse

    # Housekeeping
    retries: Dict[str, int]
    tool_calls: List[ToolCall]
    errors: List[Dict[str, Any]]

    # Final output
    final_decision: Decision
    final_bundle: Dict[str, Any]