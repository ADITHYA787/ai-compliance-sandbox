from __future__ import annotations

import asyncio
from orchestrator.graph import build_orchestrator_app


async def main():
    app = build_orchestrator_app()

    init_state = {
        "pdf_uris": ["s3://bucket/invoice.pdf"],
        "shipment_meta": {
            "declared_origin": "Australia",
            "product_description": "terry cotton towels",
            "quantity": 100,
            "total_cost": 10000.0,
        },
        "retries": {},
        "tool_calls": [],
        "errors": [],
    }

    out = await app.ainvoke(init_state)

    print("FINAL DECISION:", out.get("final_decision"))
    print("CONFIDENCE:", out.get("confidence"))
    print("HTS:", (out.get("hts_final") or {}).get("code"))
    print("HTS DUTY RATE:", (out.get("hts_final") or {}).get("duty_rate"))
    print("ESTIMATED DUTY:", (out.get("hts_final") or {}).get("estimated_duty"))
    print("COMPLIANCE RISK:", out.get("compliance_risk"))
    print("COMPLIANCE GATE:", (out.get("compliance_final") or {}).get("gate"))
    print("TOOL CALLS:", len(out.get("tool_calls", [])))
    print("ERRORS:", out.get("errors", []))


if __name__ == "__main__":
    asyncio.run(main())