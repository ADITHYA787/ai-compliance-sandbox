from __future__ import annotations

from typing import Any, Dict, List, Literal, TypedDict


Risk = Literal["low", "medium", "high"]
Decision = Literal["approve", "needs_review", "reject"]
Route = Literal["ingestion", "hts", "compliance_ingestion", "compliance", "confidence", "human_review", "finalize"]


class ToolCall(TypedDict, total=False):
    tool: str
    method: str
    request_id: str
    timestamp: str
    status: Literal["ok", "error"]
    meta: Dict[str, Any]


class OrchestratorState(TypedDict, total=False):
    pdf_uris: List[str]
    shipment_meta: Dict[str, Any]

    extracted_json: Dict[str, Any]
    doc_quality: Dict[str, Any]

    hts_candidates: List[Dict[str, Any]]
    hts_final: Dict[str, Any]

    compliance_payload: Dict[str, Any]
    compliance_findings: List[Dict[str, Any]]
    compliance_risk: Risk
    compliance_final: Dict[str, Any]

    route: Route
    confidence: float
    needs_human_review: bool
    awaiting_human: bool
    human_response: Dict[str, Any]
    retries: Dict[str, int]
    errors: List[Dict[str, Any]]

    tool_calls: List[ToolCall]

    final_decision: Decision
    final_bundle: Dict[str, Any]