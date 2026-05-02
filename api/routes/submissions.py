from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from langgraph.types import Command

from langgraph_orchestrator.orchestrator.graph import build_orchestrator_app

router = APIRouter()

# In-memory store: { submission_id -> submission record }
_submissions: Dict[str, Dict[str, Any]] = {}

# Single shared orchestrator app instance (lazy init)
_app = None


def _get_app():
    global _app
    if _app is None:
        _app = build_orchestrator_app()
    return _app


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _config(submission_id: str) -> Dict[str, Any]:
    return {"configurable": {"thread_id": submission_id}}


# =============================================================
# Pydantic models
# =============================================================

class SubmissionRequest(BaseModel):
    pdf_uris: List[str]
    shipment_meta: Optional[Dict[str, Any]] = None


class ReviewRequest(BaseModel):
    action: Literal["approve", "reject", "correct"]
    notes: Optional[str] = None
    overrides: Optional[Dict[str, Any]] = None


# =============================================================
# Background helpers
# =============================================================

async def _run_orchestrator(submission_id: str, initial_state: Dict[str, Any]) -> None:
    """Run the orchestrator graph. Handles interrupt (HITL) and completion."""
    app = _get_app()
    config = _config(submission_id)

    _submissions[submission_id]["status"] = "running"
    _submissions[submission_id]["updated_at"] = _utc_now()

    try:
        result = await app.ainvoke(initial_state, config=config)
        _apply_result(submission_id, result, app, config)

    except Exception as e:
        _submissions[submission_id]["status"] = "error"
        _submissions[submission_id]["error"] = str(e)
        _submissions[submission_id]["updated_at"] = _utc_now()


async def _resume_orchestrator(submission_id: str, human_response: Dict[str, Any]) -> None:
    """Resume a paused graph after human review."""
    app = _get_app()
    config = _config(submission_id)

    _submissions[submission_id]["status"] = "resuming"
    _submissions[submission_id]["updated_at"] = _utc_now()

    try:
        result = await app.ainvoke(Command(resume=human_response), config=config)
        _apply_result(submission_id, result, app, config)

    except Exception as e:
        _submissions[submission_id]["status"] = "error"
        _submissions[submission_id]["error"] = str(e)
        _submissions[submission_id]["updated_at"] = _utc_now()


def _apply_result(submission_id: str, result: Dict[str, Any], app, config: Dict) -> None:
    """Check if graph finished or is suspended waiting for human input."""
    graph_state = app.get_state(config)

    if graph_state.next:
        # Graph is paused at interrupt() — extract the interrupt payload
        interrupt_payload: Dict[str, Any] = {}
        for task in graph_state.tasks:
            for intr in task.interrupts or []:
                interrupt_payload = intr.value if hasattr(intr, "value") else {}
                break

        _submissions[submission_id]["status"] = "awaiting_review"
        _submissions[submission_id]["interrupt_payload"] = interrupt_payload
    else:
        _submissions[submission_id]["status"] = "complete"
        _submissions[submission_id]["final_decision"] = result.get("final_decision")
        _submissions[submission_id]["final_bundle"] = result.get("final_bundle", {})

    _submissions[submission_id]["updated_at"] = _utc_now()


# =============================================================
# POST /v1/submissions — start a new compliance run
# =============================================================

@router.post("/submissions", status_code=202)
async def create_submission(req: SubmissionRequest) -> Dict[str, Any]:
    """
    Start a new compliance screening run.

    Supply one or more PDF URIs (HTTPS or local path) and optional shipment metadata.
    Returns a submission_id to poll for status.
    """
    if not req.pdf_uris:
        raise HTTPException(status_code=400, detail="pdf_uris cannot be empty.")

    submission_id = str(uuid.uuid4())

    _submissions[submission_id] = {
        "submission_id": submission_id,
        "status": "queued",
        "pdf_uris": req.pdf_uris,
        "shipment_meta": req.shipment_meta or {},
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
    }

    initial_state = {
        "pdf_uris": req.pdf_uris,
        "shipment_meta": req.shipment_meta or {},
    }

    asyncio.create_task(_run_orchestrator(submission_id, initial_state))

    return {"submission_id": submission_id, "status": "queued"}


# =============================================================
# GET /v1/submissions — list all submissions
# =============================================================

@router.get("/submissions")
def list_submissions() -> Dict[str, Any]:
    """List all submissions with their current status."""
    return {
        "submissions": [
            {
                "submission_id": sid,
                "status": sub["status"],
                "pdf_uris": sub.get("pdf_uris", []),
                "created_at": sub["created_at"],
                "updated_at": sub["updated_at"],
            }
            for sid, sub in _submissions.items()
        ]
    }


# =============================================================
# GET /v1/submissions/{submission_id} — poll status
# =============================================================

@router.get("/submissions/{submission_id}")
def get_submission(submission_id: str) -> Dict[str, Any]:
    """
    Poll the status of a submission.

    Status values:
      queued          — accepted, not yet started
      running         — orchestrator is processing
      awaiting_review — paused, waiting for human decision (interrupt_payload included)
      resuming        — human responded, graph is finishing
      complete        — done (final_decision + final_bundle included)
      error           — something failed (error message included)
    """
    sub = _submissions.get(submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found.")

    response: Dict[str, Any] = {
        "submission_id": submission_id,
        "status": sub["status"],
        "created_at": sub["created_at"],
        "updated_at": sub["updated_at"],
    }

    if sub["status"] == "awaiting_review":
        response["interrupt_payload"] = sub.get("interrupt_payload", {})

    if sub["status"] == "complete":
        response["final_decision"] = sub.get("final_decision")
        response["final_bundle"] = sub.get("final_bundle", {})

    if sub["status"] == "error":
        response["error"] = sub.get("error")

    return response


# =============================================================
# POST /v1/submissions/{submission_id}/review — HITL action
# =============================================================

@router.post("/submissions/{submission_id}/review", status_code=202)
async def review_submission(submission_id: str, req: ReviewRequest) -> Dict[str, Any]:
    """
    Submit a human review decision to resume a paused orchestrator run.

    action:    "approve" | "reject" | "correct"
    notes:     free-text reviewer comment
    overrides: optional field corrections, e.g. {"hts_code": "6109.10.00"}
    """
    sub = _submissions.get(submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found.")

    if sub["status"] != "awaiting_review":
        raise HTTPException(
            status_code=400,
            detail=f"Submission is not awaiting review. Current status: '{sub['status']}'.",
        )

    human_response = {
        "action": req.action,
        "notes": req.notes or "",
        "overrides": req.overrides or {},
        "reviewed_at": _utc_now(),
    }

    asyncio.create_task(_resume_orchestrator(submission_id, human_response))

    return {"submission_id": submission_id, "status": "resuming"}


# =============================================================
# GET /v1/submissions/{submission_id}/report — final report
# =============================================================

@router.get("/submissions/{submission_id}/report")
def get_report(submission_id: str) -> Dict[str, Any]:
    """
    Retrieve the final compliance report for a completed submission.

    Only available when status == 'complete'.
    """
    sub = _submissions.get(submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found.")

    if sub["status"] != "complete":
        raise HTTPException(
            status_code=400,
            detail=f"Report not ready. Current status: '{sub['status']}'.",
        )

    return {
        "submission_id": submission_id,
        "final_decision": sub.get("final_decision"),
        "final_bundle": sub.get("final_bundle", {}),
        "generated_at": _utc_now(),
    }
