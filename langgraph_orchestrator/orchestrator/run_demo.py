from __future__ import annotations

import asyncio
import uuid

from orchestrator.graph import build_orchestrator_app

try:
    from langgraph.types import Command  # type: ignore
except Exception:
    Command = None


def make_thread_id(user_id: str) -> str:
    return f"{user_id}:{uuid.uuid4().hex}"


async def main():
    app = build_orchestrator_app(db_path="./orchestrator_checkpoints.sqlite")

    user_id = "user_123"
    thread_id = make_thread_id(user_id)

    init_state = {
        "user_id": user_id,
        "thread_id": thread_id,
        "product_name": "Cotton T-shirt",
        "product_description": "100% cotton knitted t-shirt for adults",
        "shipment_meta": {"declared_origin": "VN"},
        "retries": {},
        "tool_calls": [],
        "errors": [],
    }

    config = {"configurable": {"thread_id": thread_id}}

    out = await app.ainvoke(init_state, config=config)

    if out.get("awaiting_human") and not out.get("human_response"):
        print("\n== PAUSED FOR HUMAN REVIEW ==")
        print("thread_id:", thread_id)
        print("reason:", (out.get("human_request") or {}).get("reason"))

        human_response = {"decision": "needs_review", "notes": "Send to analyst."}

        if Command is not None:
            out = await app.ainvoke(Command(resume={"human_response": human_response}), config=config)
        else:
            out = await app.ainvoke({"human_response": human_response}, config=config)

    print("\n== FINAL ==")
    print("decision:", out.get("final_decision"))
    print("gate:", (out.get("compliance_final") or {}).get("gate"))
    print("risk:", out.get("compliance_risk"))
    print("recommended_action:", (out.get("compliance_final") or {}).get("recommended_action"))


if __name__ == "__main__":
    asyncio.run(main())