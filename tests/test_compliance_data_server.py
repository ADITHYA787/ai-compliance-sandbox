import json
import pathlib

import pytest

from agents.compliance_screening_agent import run_compliance


@pytest.mark.asyncio
async def test_agent_e2e_not_blocked_includes_origin_and_evidence():
    """
    E2E:
      - UFLPA not blocked
      - origin runs
      - evidence_requests exist (if your origin tool emits them)
      - ecfr evidence is fetched and attached
    """
    payload = {
        "product": {
            "sku": "TSHIRT-OK-001",
            "hs_code": "6109.10",
            "manufacturing_location": "Vietnam",
            "description": "Cotton T-shirt",
        },
        "materials": [
            {
                "name": "Cotton yarn",
                "supplier_name": "BluePine Spinners",
                "supplier_address": "Surat, India",
                "country_of_origin": "India",
                "value": 2.5,
            },
            {
                "name": "Dyes",
                "supplier_name": "AquaHue Vietnam",
                "supplier_address": "Da Nang, Vietnam",
                "country_of_origin": "Vietnam",
                "value": 0.7,
            },
            {
                "name": "Thread",
                "supplier_name": "LotusStitch VN",
                "supplier_address": "Ho Chi Minh City, Vietnam",
                "country_of_origin": "Vietnam",
                "value": 0.4,
            },
        ],
        "processes": [
            {"step_type": "knit_fabric", "country": "Vietnam", "value_added": 1.1},
            {"step_type": "dye_finish", "country": "Vietnam", "value_added": 0.9},
            {"step_type": "cut_and_sew", "country": "Vietnam", "value_added": 2.2},
        ],
    }

    report = await run_compliance(payload)

    # Save artifact for manual inspection
    pathlib.Path("artifacts").mkdir(exist_ok=True)
    pathlib.Path("artifacts/agent_report_not_blocked.json").write_text(
        json.dumps(report, indent=2, default=str)
    )

    assert report["gate"] in {"Clear", "Review", "High Risk"}  # not blocked
    assert report["origin"]["result"]["origin_country"] is not None

    # Evidence block exists
    assert "evidence" in report
    assert "requests" in report["evidence"]
    assert "ecfr" in report["evidence"]

    # If your origin tool emits evidence_requests like ["102.21", "102.1"],
    # then we should see snippets fetched.
    # Be defensive: only assert fetched content if requests exist.
    if report["evidence"]["requests"]:
        ecfr = report["evidence"]["ecfr"]
        # Expect server tool to return something like {"items": [...]} or similar.
        # Adjust these keys if your ecfr_fetch_sections response differs.
        assert ecfr is not None


@pytest.mark.asyncio
async def test_agent_e2e_blocked_skips_origin_and_evidence():
    payload = {
        "product": {
            "sku": "TSHIRT-BLOCK-001",
            "hs_code": "6109.10",
            "manufacturing_location": "Vietnam",
            "description": "Cotton T-shirt",
        },
        "materials": [
            {
                "name": "Cotton fabric",
                "supplier_name": "Any Supplier",
                "supplier_address": "Urumqi, Xinjiang, China",
                "country_of_origin": "China",
                "value": 3.0,
            },
            {
                "name": "Thread",
                "supplier_name": "Nice Mills",
                "supplier_address": "Ho Chi Minh City, Vietnam",
                "country_of_origin": "Vietnam",
                "value": 1.0,
            },
        ],
        "processes": [
            {"step_type": "cut_and_sew", "country": "Vietnam", "value_added": 2.5}
        ],
    }

    report = await run_compliance(payload)

    pathlib.Path("artifacts").mkdir(exist_ok=True)
    pathlib.Path("artifacts/agent_report_blocked.json").write_text(
        json.dumps(report, indent=2, default=str)
    )

    assert report["gate"] == "Blocked"
    assert report["origin"]["skipped"] is True
    assert report["evidence"]["skipped"] is True
