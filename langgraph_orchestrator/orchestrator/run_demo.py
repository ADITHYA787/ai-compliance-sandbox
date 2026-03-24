from __future__ import annotations

import asyncio
from langgraph.types import Command

from orchestrator.graph import build_orchestrator_app


async def main():
    app = build_orchestrator_app()

    init_state = {
        "pdf_uris": ["s3://bucket/invoice.pdf"],
        "shipment_meta": {"declared_origin": "VN"},
        "retries": {},
        "tool_calls": [],
        "errors": [],
    }

    config = {"configurable": {"thread_id": "demo-case-001"}}

    out = await app.ainvoke(init_state, config=config)

    # If the graph interrupted for HITL, out will contain an interrupt payload.
    interrupt_payload = None
    if isinstance(out, dict):
        interrupt_payload = out.get("__interrupt__") or out.get("interrupt")

    if interrupt_payload is not None:
        print("\n--- HITL REQUIRED ---")
        print("Interrupt payload:", interrupt_payload)

        # Simulate a human decision (replace this with your HITL dashboard input)
        human_decision = {
            "action": "approve",  # or "reject" / "correct"
            "notes": "Reviewed and approved in demo.",
            "overrides": {},
        }

        out = await app.ainvoke(Command(resume=human_decision), config=config)

    print("FINAL DECISION:", out.get("final_decision"))
    print("CONFIDENCE:", out.get("confidence"))
    print("HTS:", (out.get("hts_final") or {}).get("code"))
    print("COMPLIANCE RISK:", out.get("compliance_risk"))
    print("COMPLIANCE GATE:", (out.get("compliance_final") or {}).get("gate"))
    print("TOOL CALLS:", len(out.get("tool_calls", [])))


if __name__ == "__main__":
    asyncio.run(main())