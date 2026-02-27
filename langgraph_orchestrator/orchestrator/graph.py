from __future__ import annotations

from pathlib import Path
from langgraph.graph import StateGraph, END

from .state import OrchestratorState
from .router import supervisor_router, post_confidence_router
from .nodes import (
    run_ingestion_agent,
    run_hts_agent,
    build_compliance_payload,
    run_compliance_agent,
    confidence_gate,
    human_review,
    finalize,
)
from .policies import DEFAULT_POLICIES


def _default_checkpointer(db_path: str | None = None):
    """
    Needed for true pause/resume.
    """
    try:
        from langgraph.checkpoint.sqlite import SqliteSaver  # type: ignore
        path = Path(db_path or "./orchestrator_checkpoints.sqlite").resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        return SqliteSaver(str(path))
    except Exception:
        pass

    try:
        from langgraph.checkpoint.memory import MemorySaver  # type: ignore
        return MemorySaver()
    except Exception:
        return None


def build_orchestrator_app(db_path: str | None = None):
    g = StateGraph(OrchestratorState)

    g.add_node("ingestion", run_ingestion_agent)
    g.add_node("hts", run_hts_agent)
    g.add_node("compliance_ingestion", build_compliance_payload)
    g.add_node("compliance", run_compliance_agent)  # async
    g.add_node("confidence", lambda s: confidence_gate(s, DEFAULT_POLICIES))
    g.add_node("human_review", human_review)
    g.add_node("finalize", lambda s: finalize(s, DEFAULT_POLICIES))

    g.set_conditional_entry_point(
        lambda s: supervisor_router(s, DEFAULT_POLICIES),
        {
            "ingestion": "ingestion",
            "hts": "hts",
            "compliance_ingestion": "compliance_ingestion",
            "compliance": "compliance",
            "confidence": "confidence",
            "human_review": "human_review",
            "finalize": "finalize",
        },
    )

    for node in ["ingestion", "hts", "compliance_ingestion", "compliance"]:
        g.add_conditional_edges(
            node,
            lambda s: supervisor_router(s, DEFAULT_POLICIES),
            {
                "ingestion": "ingestion",
                "hts": "hts",
                "compliance_ingestion": "compliance_ingestion",
                "compliance": "compliance",
                "confidence": "confidence",
                "human_review": "human_review",
                "finalize": "finalize",
            },
        )

    g.add_conditional_edges(
        "confidence",
        lambda s: post_confidence_router(s, DEFAULT_POLICIES),
        {
            "ingestion": "ingestion",
            "hts": "hts",
            "compliance_ingestion": "compliance_ingestion",
            "human_review": "human_review",
            "finalize": "finalize",
        },
    )

    g.add_edge("human_review", "confidence")
    g.add_edge("finalize", END)

    checkpointer = _default_checkpointer(db_path)
    if checkpointer is not None:
        return g.compile(checkpointer=checkpointer)

    return g.compile()