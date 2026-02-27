from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from .state import OrchestratorState
from .policies import OrchestratorPolicies, DEFAULT_POLICIES, requires_human_review

# IMPORTANT: this must exist in your compliance engine repo
from compliance_screening_agent import run_compliance  # type: ignore

# LangGraph HITL primitive varies by version; safe fallback
try:
    from langgraph.types import interrupt  # type: ignore
except Exception:  # pragma: no cover
    interrupt = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bump_retry(state: OrchestratorState, key: str) -> None:
    state.setdefault("retries", {})
    state["retries"][key] = state["retries"].get(key, 0) + 1


def _log_tool_call(state: OrchestratorState, tool: str, method: str, status: str, meta: Dict[str, Any] | None = None):
    state.setdefault("tool_calls", [])
    state["tool_calls"].append(
        {"tool": tool, "method": method, "timestamp": _utc_now(), "status": status, "meta": meta or {}}
    )


def _safe_str(x: Any) -> str:
    return x if isinstance(x, str) else ""


def _safe_dict(x: Any) -> Dict[str, Any]:
    return x if isinstance(x, dict) else {}


def _safe_list(x: Any) -> List[Any]:
    return x if isinstance(x, list) else []


# -------------------------
# 1) Ingestion (stub)
# -------------------------
def run_ingestion_agent(state: OrchestratorState) -> OrchestratorState:
    """
    Stub ingestion. Replace with your real ingestion later.
    Produces extracted_json + doc_quality so the pipeline runs end-to-end.
    """
    _bump_retry(state, "ingestion")
    _log_tool_call(state, tool="document-processor", method="extract", status="ok", meta={"source": "stub"})

    product_name = _safe_str(state.get("product_name")) or "Cotton T-shirt"
    product_desc = _safe_str(state.get("product_description")) or "100% cotton knitted t-shirt"

    state["extracted_json"] = {
        "product_name": product_name,
        "product_description": product_desc,
        "line_items": [{"description": product_name, "qty": 100, "unit_price": 5.0}],
        "declared_origin": _safe_dict(state.get("shipment_meta")).get("declared_origin", "VN"),
    }
    state["doc_quality"] = {"score": 0.82, "missing_fields": []}
    return state


# -------------------------
# 2) HTS (stub)
# -------------------------
def run_hts_agent(state: OrchestratorState) -> OrchestratorState:
    """
    Stub HTS. Replace with your real HTS step later.
    """
    _bump_retry(state, "hts")
    _log_tool_call(state, tool="hts-agent", method="classify", status="ok", meta={"source": "stub"})

    state["hts_candidates"] = [
        {"code": "6109.10.00", "score": 0.78, "evidence_refs": ["ruling:ABC123"]},
        {"code": "6109.90.10", "score": 0.62, "evidence_refs": ["ruling:XYZ789"]},
    ]
    state["hts_final"] = {
        "code": "6109.10.00",
        "confidence": 0.78,
        "rationale": "Most likely classification based on description + prior rulings.",
        "evidence_refs": ["ruling:ABC123"],
    }
    return state


# -------------------------
# 3) Compliance ingestion (REAL) => EXACT schema for MCP tools
# -------------------------
def build_compliance_payload(state: OrchestratorState) -> OrchestratorState:
    """
    Builds payload EXACTLY matching MCP tool signatures in compliance_data_server.py:

      uflpa_screen_from_bom(product: dict, materials: list[dict], processes: optional list[dict])
      textile_origin_determination(product: dict, materials: list[dict], processes: optional list[dict])

    So payload MUST be:
      {"product": {...}, "materials": [...], "processes": [...]}
    """
    _bump_retry(state, "compliance_ingestion")

    extracted = _safe_dict(state.get("extracted_json"))
    shipment = _safe_dict(state.get("shipment_meta"))
    hts = _safe_dict(state.get("hts_final"))

    product_name = _safe_str(state.get("product_name")) or _safe_str(extracted.get("product_name"))
    product_desc = _safe_str(state.get("product_description")) or _safe_str(extracted.get("product_description"))

    product: Dict[str, Any] = {
        "name": product_name,
        "description": product_desc,
        "sku": _safe_str(extracted.get("sku")) or _safe_str(shipment.get("sku")),
        "hs_code": _safe_str(hts.get("code")) or _safe_str(extracted.get("hs_code")) or _safe_str(shipment.get("hs_code")),
        "manufacturing_location": _safe_str(shipment.get("manufacturing_location")),
        "declared_origin": _safe_str(shipment.get("declared_origin")) or _safe_str(extracted.get("declared_origin")),
    }

    # materials = BOM lines
    line_items = _safe_list(extracted.get("line_items"))
    materials: List[Dict[str, Any]] = []

    if line_items:
        for li in line_items:
            li = _safe_dict(li)
            materials.append(
                {
                    "material_name": _safe_str(li.get("material_name")) or _safe_str(li.get("description")) or product_name,
                    "supplier_name": _safe_str(li.get("supplier_name")) or _safe_str(li.get("supplier")),
                    "supplier_address": _safe_str(li.get("supplier_address")) or _safe_str(li.get("address")),
                    "country_of_origin": _safe_str(li.get("country_of_origin")) or _safe_str(li.get("origin")) or product.get("declared_origin"),
                    "value": li.get("value") or li.get("unit_price"),
                    "quantity": li.get("qty") or li.get("quantity"),
                    "notes": _safe_str(li.get("notes")),
                }
            )
    else:
        materials.append(
            {
                "material_name": product_name or "Unknown product",
                "supplier_name": _safe_str(shipment.get("supplier_name")),
                "supplier_address": _safe_str(shipment.get("supplier_address")),
                "country_of_origin": product.get("declared_origin"),
                "value": shipment.get("value"),
                "quantity": shipment.get("quantity"),
                "notes": product_desc,
            }
        )

    # processes = optional manufacturing steps
    processes: List[Dict[str, Any]] = []
    processes_in = shipment.get("processes")
    if isinstance(processes_in, list):
        for p in processes_in:
            p = _safe_dict(p)
            processes.append(
                {
                    "step_type": _safe_str(p.get("step_type")),
                    "country": _safe_str(p.get("country")),
                    "value_added": p.get("value_added"),
                    "notes": _safe_str(p.get("notes")),
                }
            )

    payload: Dict[str, Any] = {"product": product, "materials": materials, "processes": processes}

    _log_tool_call(
        state,
        tool="compliance-ingestion",
        method="build_payload",
        status="ok",
        meta={"materials_count": len(materials), "processes_count": len(processes)},
    )
    state["compliance_payload"] = payload
    return state


# -------------------------
# 4) Compliance node (calls your real compliance agent)
# -------------------------
async def run_compliance_agent(state: OrchestratorState) -> OrchestratorState:
    _bump_retry(state, "compliance")
    try:
        payload = state.get("compliance_payload")
        if not isinstance(payload, dict):
            raise ValueError("Missing compliance_payload. Run build_compliance_payload first.")

        _log_tool_call(state, tool="compliance-screening-agent", method="run_compliance", status="ok")

        report = await run_compliance(payload)
        state["compliance_final"] = report

        # report["uflpa"]["details"]["results"] contains entity results with risk_level
        uflpa = _safe_dict(report.get("uflpa"))
        details = _safe_dict(uflpa.get("details"))
        results = details.get("results") or []
        state["compliance_findings"] = results if isinstance(results, list) else []

        # gate: Clear / Review / High Risk / Blocked
        gate = report.get("gate", "Review")
        if gate == "Clear":
            state["compliance_risk"] = "low"
        elif gate in ("Review", "High Risk"):
            state["compliance_risk"] = "medium"
        else:  # Blocked
            state["compliance_risk"] = "high"

    except Exception as e:
        _log_tool_call(state, tool="compliance-screening-agent", method="run_compliance", status="error", meta={"error": str(e)})
        state.setdefault("errors", []).append({"step": "compliance", "error": str(e)})
        state["compliance_risk"] = "high"
        state["compliance_final"] = {"error": str(e)}
        state["compliance_findings"] = []

    return state


# -------------------------
# 5) Confidence gate + HITL trigger
# -------------------------
def confidence_gate(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> OrchestratorState:
    doc_score = float(_safe_dict(state.get("doc_quality")).get("score", 0.0))
    hts_conf = float(_safe_dict(state.get("hts_final")).get("confidence", 0.0))
    comp_risk = state.get("compliance_risk", "medium")

    # Aggregate confidence
    confidence = 0.4 * doc_score + 0.6 * hts_conf
    state["confidence"] = float(confidence)

    # Risk heuristic
    risk_score = 0.0
    if comp_risk == "medium":
        risk_score += 0.35
    elif comp_risk == "high":
        risk_score += 0.85
    risk_score += max(0.0, 0.7 - doc_score) * 0.5
    risk_score += max(0.0, 0.7 - hts_conf) * 0.5
    state["risk_score"] = float(min(1.0, risk_score))

    needs_human, reason = requires_human_review(state, policies)
    state["needs_human_review"] = bool(needs_human)

    if needs_human and not state.get("human_response"):
        state["awaiting_human"] = True
        state["human_request"] = {
            "reason": reason,
            "question": "Approve / Reject / Needs review? Optionally override HTS code or origin.",
            "suggested_action": "Review",
            "context": {
                "confidence": state.get("confidence"),
                "risk_score": state.get("risk_score"),
                "doc_quality": state.get("doc_quality"),
                "hts_final": state.get("hts_final"),
                "compliance_risk": state.get("compliance_risk"),
                "compliance_final": state.get("compliance_final"),
                "compliance_payload": state.get("compliance_payload"),
            },
        }
    else:
        state["awaiting_human"] = False

    return state


# -------------------------
# 6) Human review node (pause/resume)
# -------------------------
def human_review(state: OrchestratorState) -> OrchestratorState:
    if state.get("human_response"):
        resp = _safe_dict(state.get("human_response"))

        if resp.get("override_hts_code") and isinstance(state.get("hts_final"), dict):
            state["hts_final"]["code"] = resp["override_hts_code"]
            state["hts_final"]["confidence"] = max(float(state["hts_final"].get("confidence", 0.0)), 0.90)
            state["hts_final"]["rationale"] = (state["hts_final"].get("rationale") or "") + " | Overridden by human."

        if resp.get("override_origin"):
            state.setdefault("shipment_meta", {})
            state["shipment_meta"]["declared_origin"] = resp["override_origin"]

        state["awaiting_human"] = False
        return state

    state["awaiting_human"] = True
    req = state.get("human_request") or {
        "reason": "Manual review requested",
        "question": "Approve / Reject / Needs review?",
        "suggested_action": "Review",
        "context": {},
    }

    _log_tool_call(state, tool="human-review", method="interrupt", status="ok", meta={"reason": req.get("reason")})

    if interrupt is not None:
        interrupt(req)

    return state


# -------------------------
# 7) Finalize
# -------------------------
def finalize(state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES) -> OrchestratorState:
    human = _safe_dict(state.get("human_response"))
    if human.get("decision") in ("approve", "reject", "needs_review"):
        decision = human["decision"]
    else:
        comp_risk = state.get("compliance_risk", "medium")
        conf = float(state.get("confidence", 0.0))
        if comp_risk == "high" or state.get("needs_human_review"):
            decision = "needs_review"
        elif conf >= policies.min_confidence_to_approve:
            decision = "approve"
        else:
            decision = "needs_review"

    state["final_decision"] = decision
    state["final_bundle"] = {
        "thread_id": state.get("thread_id"),
        "user_id": state.get("user_id"),
        "decision": decision,
        "confidence": state.get("confidence"),
        "risk_score": state.get("risk_score"),
        "needs_human_review": state.get("needs_human_review"),
        "awaiting_human": state.get("awaiting_human"),
        "human_request": state.get("human_request"),
        "human_response": state.get("human_response"),
        "compliance_risk": state.get("compliance_risk"),
        "compliance_final": state.get("compliance_final"),
        "compliance_payload": state.get("compliance_payload"),
        "hts_final": state.get("hts_final"),
        "tool_calls": state.get("tool_calls", []),
        "errors": state.get("errors", []),
        "timestamp": _utc_now(),
    }
    return state