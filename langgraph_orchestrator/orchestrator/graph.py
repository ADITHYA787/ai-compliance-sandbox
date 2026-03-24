from __future__ import annotations

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

from .state import OrchestratorState
from .router import supervisor_router, post_confidence_router
from .nodes import (
    run_ingestion_agent,
    run_hts_agent,
    run_compliance_agent,  # async
    human_review_node,
    confidence_gate,
    finalize,
)
from .policies import DEFAULT_POLICIES


def build_orchestrator_app(checkpointer=None):
    g = StateGraph(OrchestratorState)

    g.add_node("ingestion", run_ingestion_agent)
    g.add_node("hts", run_hts_agent)
    g.add_node("compliance", run_compliance_agent)  # ✅ async node
    g.add_node("human_review", human_review_node)   # ✅ HITL
    g.add_node("confidence", lambda s: confidence_gate(s, DEFAULT_POLICIES))
    g.add_node("finalize", lambda s: finalize(s, DEFAULT_POLICIES))

    g.set_conditional_entry_point(
        lambda s: supervisor_router(s, DEFAULT_POLICIES),
        {
            "ingestion": "ingestion",
            "hts": "hts",
            "compliance": "compliance",
            "confidence": "confidence",
            "human_review": "human_review",
            "finalize": "finalize",
        },
    )

    for node in ["ingestion", "hts", "compliance"]:
        g.add_conditional_edges(
            node,
            lambda s: supervisor_router(s, DEFAULT_POLICIES),
            {
                "ingestion": "ingestion",
                "hts": "hts",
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
            "human_review": "human_review",
            "finalize": "finalize",
        },
    )

    # after human review -> finalize
    g.add_edge("human_review", "finalize")
    g.add_edge("finalize", END)

    if checkpointer is None:
        checkpointer = MemorySaver()

    return g.compile(checkpointer=checkpointer)