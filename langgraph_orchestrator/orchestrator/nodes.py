from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from .state import OrchestratorState
from .policies import OrchestratorPolicies, DEFAULT_POLICIES


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bump_retry(state: OrchestratorState, key: str) -> None:
    state.setdefault("retries", {})
    state["retries"][key] = state["retries"].get(key, 0) + 1


def _log_tool_call(state: OrchestratorState, tool: str, method: str, status: str, meta: Dict[str, Any] | None = None):
    state.setdefault("tool_calls", [])
    state["tool_calls"].append({
        "tool": tool,
        "method": method,
        "timestamp": _utc_now(),
        "status": status,  # "ok" | "error"
        "meta": meta or {},
    })


# -------------------------
# Agent nodes (STUBS)
# Replace bodies with real agent calls (which internally call MCP via JSON-RPC)
# -------------------------

def run_ingestion_agent(state: OrchestratorState) -> OrchestratorState:
    _bump_retry(state, "ingestion")

    # STUB: pretend MCP doc processor extracted data
    _log_tool_call(state, tool="document-processor", method="extract", status="ok", meta={"source": "stub"})

    state["extracted_json"] = {
        "line_items": [
            {"description": "Cotton t-shirt", "qty": 100, "unit_price": 5.0},
        ],
        "parties": {"exporter": "Example Export LLC", "importer": "Example Import Inc"},
        "declared_origin": "VN",
    }
    state["doc_quality"] = {"score": 0.82, "missing_fields": []}
    return state


def run_hts_agent(state: OrchestratorState) -> OrchestratorState:
    _bump_retry(state, "hts")

    # STUB: pretend dense search + duty verification ran
    _log_tool_call(state, tool="legal-memory-server", method="dense_search", status="ok", meta={"source": "stub"})
    _log_tool_call(state, tool="compliance-data-server", method="verify_duty", status="ok", meta={"source": "stub"})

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


def run_compliance_agent(state: OrchestratorState) -> OrchestratorState:
    _bump_retry(state, "compliance")

    # STUB: pretend screening checks ran
    _log_tool_call(state, tool="compliance-data-server", method="uflpa_screen", status="ok", meta={"source": "stub"})

    state["compliance_findings"] = []
    state["compliance_risk"] = "low"
    state["compliance_final"] = {"summary": "No matches found. Low risk."}
    return state


# -------------------------
# Confidence gate + finalize
# -------------------------

def confidence_gate(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> OrchestratorState:
    doc_score = float(state.get("doc_quality", {}).get("score", 0.0))
    hts_conf = float(state.get("hts_final", {}).get("confidence", 0.0))
    comp_risk = state.get("compliance_risk", "medium")

    # Simple scoring v1: weighted doc + HTS, then hard override for high risk
    score = 0.4 * doc_score + 0.6 * hts_conf
    state["confidence"] = float(score)

    # Human review logic
    if comp_risk == "high":
        state["needs_human_review"] = True
    else:
        # If not high risk, only escalate if we can’t fix via retries (router decides next)
        state["needs_human_review"] = False

    return state


def finalize(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> OrchestratorState:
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
        "confidence": state.get("confidence"),
        "decision": decision,
        "tool_calls": state.get("tool_calls", []),
        "errors": state.get("errors", []),
    }
    return state
