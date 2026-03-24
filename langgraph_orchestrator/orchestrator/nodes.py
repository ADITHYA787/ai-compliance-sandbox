from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from langgraph.types import interrupt

from .state import OrchestratorState
from .policies import OrchestratorPolicies, DEFAULT_POLICIES

from compliance_screening_agent import run_compliance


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
            "status": status,  # "ok" | "error"
            "meta": meta or {},
        }
    )


# -------------------------
# Ingestion node (STUB - unchanged)
# -------------------------
def run_ingestion_agent(state: OrchestratorState) -> OrchestratorState:
    _bump_retry(state, "ingestion")

    _log_tool_call(
        state,
        tool="document-processor",
        method="extract",
        status="ok",
        meta={"source": "stub"},
    )

    state["extracted_json"] = {
        "line_items": [{"description": "Cotton t-shirt", "qty": 100, "unit_price": 5.0}],
        "parties": {"exporter": "Example Export LLC", "importer": "Example Import Inc"},
        "declared_origin": "VN",
    }
    state["doc_quality"] = {"score": 0.82, "missing_fields": []}
    return state


# -------------------------
# HTS node (STUB - unchanged)
# -------------------------
def run_hts_agent(state: OrchestratorState) -> OrchestratorState:
    _bump_retry(state, "hts")

    _log_tool_call(
        state,
        tool="legal-memory-server",
        method="dense_search",
        status="ok",
        meta={"source": "stub"},
    )
    _log_tool_call(
        state,
        tool="compliance-data-server",
        method="verify_duty",
        status="ok",
        meta={"source": "stub"},
    )

    state["hts_candidates"] = [
        {"code": "6109.10.00", "score": 0.78, "evidence_refs": ["ruling:ABC123"]},
        {"code": "6109.90.10", "score": 0.62, "evidence_refs": ["ruling:XYZ789"]},
    ]
    state["hts_final"] = {
        "code": "6109.10.00",
        "confidence": 0.78,
        "rationale": "Knitted cotton t-shirt classification based on prior rulings.",
        "evidence_refs": ["ruling:ABC123"],
    }
    return state


# -------------------------
# Compliance node (REAL - calls your compliance_screening_agent)
# -------------------------
async def run_compliance_agent(state: OrchestratorState) -> OrchestratorState:
    """
    Integrates the real Compliance Screening Agent graph (async) via run_compliance(payload).

    We:
      - build payload from extracted_json + shipment_meta (you can adjust mapping)
      - await run_compliance(payload)
      - map report -> orchestrator state fields:
          compliance_final: full report
          compliance_findings: UFLPA results list if present
          compliance_risk: derived from report["gate"]
    """
    _bump_retry(state, "compliance")

    try:
        extracted = state.get("extracted_json", {}) or {}
        shipment_meta = state.get("shipment_meta", {}) or {}

        payload = {
            "extracted_json": extracted,
            "shipment_meta": shipment_meta,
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
        state["compliance_final"] = {"error": str(e), "note": "Compliance agent failed; defaulting to high risk."}
        state["compliance_findings"] = []

    return state


# -------------------------
# Human Review node (HITL)
# -------------------------
def human_review_node(state: OrchestratorState) -> OrchestratorState:
    """Pause the graph for human intervention.

    The execution will halt here and return an interrupt payload to the caller/UI.
    The UI resumes the graph with a payload like:
      {"action": "approve"|"reject"|"correct", "notes": "...", "overrides": {...}}
    """
    state["human_review_status"] = "pending"
    state["human_review_required"] = True

    payload_for_human = {
        "confidence": state.get("confidence"),
        "needs_human_review": state.get("needs_human_review"),
        "compliance_risk": state.get("compliance_risk"),
        "doc_quality": state.get("doc_quality"),
        "hts_final": state.get("hts_final"),
        "compliance_final": state.get("compliance_final"),
        "errors": state.get("errors", []),
    }

    human_response = interrupt(payload_for_human) or {}

    state["human_notes"] = str(human_response.get("notes", ""))
    overrides = human_response.get("overrides") or {}
    state["human_overrides"] = overrides if isinstance(overrides, dict) else {}

    action = human_response.get("action", "approve")
    if action == "reject":
        state["human_review_status"] = "rejected"
    elif action == "correct":
        state["human_review_status"] = "corrected"

        # Minimal override application (extend as needed)
        if "hts_code" in state["human_overrides"] and state.get("hts_final"):
            state["hts_final"]["code"] = state["human_overrides"]["hts_code"]

        if "declared_origin" in state["human_overrides"] and state.get("extracted_json"):
            state["extracted_json"]["declared_origin"] = state["human_overrides"]["declared_origin"]
    else:
        state["human_review_status"] = "approved"

    state["human_review_required"] = False
    state["needs_human_review"] = False
    return state


# -------------------------
# Confidence gate + finalize
# -------------------------
def confidence_gate(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> OrchestratorState:
    doc_score = float(state.get("doc_quality", {}).get("score", 0.0))
    hts_conf = float(state.get("hts_final", {}).get("confidence", 0.0))
    comp_risk = state.get("compliance_risk", "medium")

    score = 0.4 * doc_score + 0.6 * hts_conf
    state["confidence"] = float(score)

    # high risk always triggers HITL
    state["needs_human_review"] = (comp_risk == "high")
    return state


def finalize(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> OrchestratorState:
    comp_risk = state.get("compliance_risk", "medium")
    conf = float(state.get("confidence", 0.0))

    # If a human explicitly rejected the case, that is final.
    if state.get("human_review_status") == "rejected":
        decision = "reject"
    else:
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
        "human_review": {
            "status": state.get("human_review_status"),
            "notes": state.get("human_notes"),
            "overrides": state.get("human_overrides"),
        },
        "tool_calls": state.get("tool_calls", []),
        "errors": state.get("errors", []),
    }
    return state