from __future__ import annotations

from orchestrator.graph import build_orchestrator_app

def main():
    app = build_orchestrator_app()

    init_state = {
        "pdf_uris": ["s3://bucket/invoice.pdf"],
        "shipment_meta": {"declared_origin": "VN"},
        "retries": {},
        "tool_calls": [],
        "errors": [],
    }

    out = app.invoke(init_state)
    print("FINAL DECISION:", out.get("final_decision"))
    print("CONFIDENCE:", out.get("confidence"))
    print("HTS:", (out.get("hts_final") or {}).get("code"))
    print("RISK:", out.get("compliance_risk"))
    print("TOOL CALLS:", len(out.get("tool_calls", [])))

if __name__ == "__main__":
    main()
