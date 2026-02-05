from __future__ import annotations

from langgraph.graph import StateGraph, END

from .state import OrchestratorState
from .router import supervisor_router, post_confidence_router
from .nodes import (
    run_ingestion_agent,
    run_hts_agent,
    run_compliance_agent,
    confidence_gate,
    finalize,
)
from .policies import DEFAULT_POLICIES


def build_orchestrator_app():
    g = StateGraph(OrchestratorState)

    # Nodes
    g.add_node("ingestion", run_ingestion_agent)
    g.add_node("hts", run_hts_agent)
    g.add_node("compliance", run_compliance_agent)
    g.add_node("confidence", lambda s: confidence_gate(s, DEFAULT_POLICIES))
    g.add_node("finalize", lambda s: finalize(s, DEFAULT_POLICIES))

    # Entry: supervisor router decides first step
    g.set_conditional_entry_point(
        lambda s: supervisor_router(s, DEFAULT_POLICIES),
        {
            "ingestion": "ingestion",
            "hts": "hts",
            "compliance": "compliance",
            "confidence": "confidence",
            "finalize": "finalize",
        },
    )

    # After each agent, go back to supervisor router (so it can skip already-complete steps)
    g.add_conditional_edges(
        "ingestion",
        lambda s: supervisor_router(s, DEFAULT_POLICIES),
        {
            "ingestion": "ingestion",
            "hts": "hts",
            "compliance": "compliance",
            "confidence": "confidence",
            "finalize": "finalize",
        },
    )

    g.add_conditional_edges(
        "hts",
        lambda s: supervisor_router(s, DEFAULT_POLICIES),
        {
            "ingestion": "ingestion",
            "hts": "hts",
            "compliance": "compliance",
            "confidence": "confidence",
            "finalize": "finalize",
        },
    )

    g.add_conditional_edges(
        "compliance",
        lambda s: supervisor_router(s, DEFAULT_POLICIES),
        {
            "ingestion": "ingestion",
            "hts": "hts",
            "compliance": "compliance",
            "confidence": "confidence",
            "finalize": "finalize",
        },
    )

    # After confidence, decide whether to retry a step or finalize
    g.add_conditional_edges(
        "confidence",
        lambda s: post_confidence_router(s, DEFAULT_POLICIES),
        {
            "ingestion": "ingestion",
            "hts": "hts",
            "finalize": "finalize",
        },
    )

    # Finalize ends the run
    g.add_edge("finalize", END)

    return g.compile()
