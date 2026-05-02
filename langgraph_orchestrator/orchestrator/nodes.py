from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from .state import OrchestratorState
from .policies import OrchestratorPolicies, DEFAULT_POLICIES

from langgraph.types import interrupt

from compliance_screening_agent import run_compliance
from hts_classification_agent import run_hts_classification
from document_ingestion_agent import run_ingestion

REQUIRED_FIELDS = ["line_items", "parties", "declared_origin"]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bump_retry(state: OrchestratorState, key: str) -> None:
    state.setdefault("retries", {})
    state["retries"][key] = state["retries"].get(key, 0) + 1


def _log_tool_call(
    state: OrchestratorState,
    tool: str,
    method: str,
    status: str,
    meta: Dict[str, Any] | None = None,
):
    state.setdefault("tool_calls", [])
    state["tool_calls"].append(
        {
            "tool": tool,
            "method": method,
            "timestamp": _utc_now(),
            "status": status,
            "meta": meta or {},
        }
    )


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


# -------------------------
# Ingestion node (REAL)
# -------------------------
async def run_ingestion_agent(state: OrchestratorState) -> OrchestratorState:
    _bump_retry(state, "ingestion")

    try:
        pdf_uris = state.get("pdf_uris") or []
        shipment_meta = state.get("shipment_meta") or {}

        report = await run_ingestion(
            pdf_uris=pdf_uris,
            shipment_meta=shipment_meta,
        )

        state["extracted_json"] = {
            "line_items": report.get("line_items") or [],
            "parties": report.get("parties") or {},
            "declared_origin": report.get("declared_origin"),
        }
        state["doc_quality"] = report.get("doc_quality") or {
            "score": 0.0,
            "missing_fields": REQUIRED_FIELDS,
        }

        _log_tool_call(
            state,
            tool="document-processor",
            method="extract_document",
            status="ok",
            meta={
                "pdf_count": len(pdf_uris),
                "items_found": len(state["extracted_json"]["line_items"]),
                "doc_quality_score": state["doc_quality"].get("score"),
            },
        )

    except Exception as e:
        _log_tool_call(
            state,
            tool="document-processor",
            method="extract_document",
            status="error",
            meta={"error": str(e)},
        )
        state.setdefault("errors", []).append({"step": "ingestion", "error": str(e)})
        state["extracted_json"] = {}
        state["doc_quality"] = {
            "score": 0.0,
            "missing_fields": ["line_items", "parties", "declared_origin"],
        }

    return state


# -------------------------
# HTS node (REAL)
# -------------------------
async def run_hts_agent(state: OrchestratorState) -> OrchestratorState:
    _bump_retry(state, "hts")

    try:
        extracted = state.get("extracted_json", {}) or {}
        shipment_meta = state.get("shipment_meta", {}) or {}
        line_items = extracted.get("line_items", []) or []

        if not line_items:
            raise ValueError("No line items found in extracted_json for HTS classification.")

        first_item = line_items[0] or {}

        product_description = (
            shipment_meta.get("product_description")
            or first_item.get("description")
            or "Unknown product"
        )

        country_of_origin = (
            shipment_meta.get("declared_origin")
            or shipment_meta.get("country_of_origin")
            or extracted.get("declared_origin")
            or "Unknown"
        )

        quantity = _safe_float(
            shipment_meta.get("quantity", first_item.get("qty", 1)),
            default=1.0,
        )

        cost = _safe_float(
            shipment_meta.get(
                "total_cost",
                first_item.get("total_price", quantity * _safe_float(first_item.get("unit_price", 0.0))),
            ),
            default=0.0,
        )

        _log_tool_call(
            state,
            tool="hts-classification-agent",
            method="run_hts_classification",
            status="ok",
            meta={
                "product_description": product_description,
                "country_of_origin": country_of_origin,
                "cost": cost,
                "quantity": quantity,
            },
        )

        result = await run_hts_classification(
            product_description=product_description,
            country_of_origin=country_of_origin,
            cost=cost,
            quantity=quantity,
        )

        state["hts_candidates"] = [
            {
                "code": c.get("code"),
                "score": float(c.get("score", 0.0) or 0.0),
                "description": c.get("description", ""),
                "evidence_refs": result.get("evidence_refs", []),
            }
            for c in (result.get("candidate_codes", []) or [])
        ]

        duty_rate = result.get("duty_rate", {}) or {}
        calculation = result.get("calculation", {}) or {}

        state["hts_final"] = {
            "code": result.get("hts_code"),
            "confidence": float(result.get("confidence", 0.0) or 0.0),
            "rationale": result.get("rationale", ""),
            "evidence_refs": result.get("evidence_refs", []),
            "duty_rate": duty_rate,
            "calculation": calculation,
            "estimated_duty": calculation.get("estimated_duty"),
            "product_description": product_description,
            "country_of_origin": country_of_origin,
            "quantity": quantity,
            "cost": cost,
        }

    except Exception as e:
        _log_tool_call(
            state,
            tool="hts-classification-agent",
            method="run_hts_classification",
            status="error",
            meta={"error": str(e)},
        )
        state.setdefault("errors", []).append({"step": "hts", "error": str(e)})

        state["hts_candidates"] = []
        state["hts_final"] = {
            "code": None,
            "confidence": 0.0,
            "rationale": f"HTS classification failed: {e}",
            "evidence_refs": [],
            "duty_rate": {},
            "calculation": {},
            "estimated_duty": 0.0,
        }

    return state


# -------------------------
# Compliance node (REAL)
# -------------------------
async def run_compliance_agent(state: OrchestratorState) -> OrchestratorState:
    _bump_retry(state, "compliance")

    try:
        payload = state.get("compliance_payload") or {
            "extracted_json": state.get("extracted_json") or {},
            "shipment_meta": state.get("shipment_meta") or {},
            "hts_final": state.get("hts_final") or {},
        }

        _log_tool_call(
            state,
            tool="compliance-screening-agent",
            method="run_compliance",
            status="ok",
            meta={"note": "Invoking compliance_screening_agent.run_compliance(payload)"},
        )

        report = await run_compliance(payload)

        state["compliance_final"] = report

        details = (report.get("uflpa", {}) or {}).get("details", {}) or {}
        findings = details.get("results") or []
        state["compliance_findings"] = findings if isinstance(findings, list) else []

        gate = report.get("gate", "Review")
        if gate == "Clear":
            state["compliance_risk"] = "low"
        elif gate == "Review":
            state["compliance_risk"] = "medium"
        else:
            state["compliance_risk"] = "high"

    except Exception as e:
        _log_tool_call(
            state,
            tool="compliance-screening-agent",
            method="run_compliance",
            status="error",
            meta={"error": str(e)},
        )
        state.setdefault("errors", []).append({"step": "compliance", "error": str(e)})

        state["compliance_risk"] = "high"
        state["compliance_final"] = {
            "error": str(e),
            "note": "Compliance agent failed; defaulting to high risk.",
        }
        state["compliance_findings"] = []

    return state


# -------------------------
# Compliance payload builder
# -------------------------
def build_compliance_payload(state: OrchestratorState) -> OrchestratorState:
    state["compliance_payload"] = {
        "extracted_json": state.get("extracted_json") or {},
        "shipment_meta": state.get("shipment_meta") or {},
        "hts_final": state.get("hts_final") or {},
    }
    return state


# -------------------------
# Human review (HITL)
# -------------------------
def human_review(state: OrchestratorState) -> OrchestratorState:
    state["awaiting_human"] = True

    review_payload = {
        "extracted_json": state.get("extracted_json"),
        "hts_final": state.get("hts_final"),
        "compliance_final": state.get("compliance_final"),
        "compliance_risk": state.get("compliance_risk"),
        "confidence": state.get("confidence"),
        "errors": state.get("errors", []),
    }

    human_response = interrupt(review_payload)

    state["awaiting_human"] = False
    state["human_response"] = human_response or {}
    return state


# -------------------------
# Confidence gate + finalize
# -------------------------
def confidence_gate(
    state: OrchestratorState,
    policies: OrchestratorPolicies = DEFAULT_POLICIES,
) -> OrchestratorState:
    doc_score = float(state.get("doc_quality", {}).get("score", 0.0))
    hts_conf = float(state.get("hts_final", {}).get("confidence", 0.0))
    comp_risk = state.get("compliance_risk", "medium")

    score = 0.4 * doc_score + 0.6 * hts_conf
    state["confidence"] = float(score)

    state["needs_human_review"] = comp_risk == "high"
    return state


def finalize(
    state: OrchestratorState,
    policies: OrchestratorPolicies = DEFAULT_POLICIES,
) -> OrchestratorState:
    comp_risk = state.get("compliance_risk", "medium")
    conf = float(state.get("confidence", 0.0))

    if comp_risk == "high":
        decision = "needs_review"
    elif state.get("needs_human_review"):
        decision = "needs_review"
    elif conf >= policies.min_confidence_to_approve:
        decision = "approve"
    else:
        decision = "needs_review"

    state["final_decision"] = decision
    state["final_bundle"] = {
        "extracted_json": state.get("extracted_json"),
        "hts_final": state.get("hts_final"),
        "compliance_final": state.get("compliance_final"),
        "compliance_risk": state.get("compliance_risk"),
        "confidence": state.get("confidence"),
        "decision": decision,
        "tool_calls": state.get("tool_calls", []),
        "errors": state.get("errors", []),
    }
    return state