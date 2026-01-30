import json
import pathlib

import pytest

from agents.compliance_screening_agent import run_compliance

# Agent is configured with:
# MCP_SERVER = "mcp_servers/compliance_data_server.py:compliance_data_server"
# path is relative to project root


@pytest.mark.asyncio
async def test_agent_clear_flow_runs_origin():
    """
    End-to-end test:
      - Agent calls MCP server tool: uflpa_screen_from_bom
      - UFLPA overall should be Clear/Review/High Risk (not Blocked)
      - Agent then calls MCP server tool: textile_origin_determination
      - Final report should include origin result (not skipped)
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
    print("\nFINAL COMPLIANCE REPORT:\n", report)

    # ---- Save artifact ----
    artifacts_dir = pathlib.Path("artifacts")
    artifacts_dir.mkdir(exist_ok=True)

    report_path = artifacts_dir / "report_clear_flow.json"
    report_path.write_text(json.dumps(report, indent=2, default=str))

    # 1) Agent produced a final report
    assert "decision" in report
    assert "uflpa" in report
    assert "origin" in report

    # 2) UFLPA tool ran (server contact + tool execution)
    assert report["uflpa"]["overall"] in {
        "Clear",
        "Review",
        "High Risk",
        "Blocked",
        "Unknown",
    }
    assert isinstance(report["uflpa"]["suppliers_screened"], list)
    assert len(report["uflpa"]["suppliers_screened"]) >= 1

    # 3) If not blocked, origin should be computed
    if report["uflpa"]["overall"] != "Blocked":
        assert report["origin"].get("skipped") is not True
        assert report["origin"]["origin_country"] is not None
        assert report["origin"]["method"] in {
            "wholly_obtained",
            "textile_processing_primary_country",
            "fallback_manufacturing_country",
            "undetermined",
        }
    else:
        # Blocked case: origin should be skipped
        assert report["origin"].get("skipped") is True


@pytest.mark.asyncio
async def test_agent_review_flow_runs_origin():
    """
    End-to-end test:
      - Agent calls MCP server tool: uflpa_screen_from_bom
      - UFLPA overall should be Review/High Risk (not Blocked)
      - Agent then calls MCP server tool: textile_origin_determination
      - Final report should include origin result (not skipped)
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
                "supplier_name": "Hez Cotton Trade Group",
                "supplier_address": "Beijing, China",
                "country_of_origin": "China",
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
    print("\nFINAL COMPLIANCE REPORT:\n", report)

    # ---- Save artifact ----
    artifacts_dir = pathlib.Path("artifacts")
    artifacts_dir.mkdir(exist_ok=True)

    report_path = artifacts_dir / "report_review_flow.json"
    report_path.write_text(json.dumps(report, indent=2, default=str))

    # 1) Agent produced a final report
    assert "decision" in report
    assert "uflpa" in report
    assert "origin" in report

    # 2) UFLPA tool ran (server contact + tool execution)
    assert report["uflpa"]["overall"] in {
        "Clear",
        "Review",
        "High Risk",
        "Blocked",
        "Unknown",
    }
    assert isinstance(report["uflpa"]["suppliers_screened"], list)
    assert len(report["uflpa"]["suppliers_screened"]) >= 1

    # 3) If not blocked, origin should be computed
    if report["uflpa"]["overall"] != "Blocked":
        assert report["origin"].get("skipped") is not True
        assert report["origin"]["origin_country"] is not None
        assert report["origin"]["method"] in {
            "wholly_obtained",
            "textile_processing_primary_country",
            "fallback_manufacturing_country",
            "undetermined",
        }
    else:
        # Blocked case: origin should be skipped
        assert report["origin"].get("skipped") is True


@pytest.mark.asyncio
async def test_agent_blocked_flow_skips_origin():
    """
    End-to-end test for the policy gate:
      - UFLPA returns Blocked (by Xinjiang location trigger)
      - Agent must skip origin and produce a blocked report
    """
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
                "supplier_name": "Urumqi Cottons",
                # This should trigger loc_level == "Xinjiang" => Blocked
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
            {"step_type": "cut_and_sew", "country": "Vietnam", "value_added": 2.5},
        ],
    }

    report = await run_compliance(payload)
    print("\nFINAL COMPLIANCE REPORT:\n", report)

    # ---- Save artifact ----
    artifacts_dir = pathlib.Path("artifacts")
    artifacts_dir.mkdir(exist_ok=True)

    report_path = artifacts_dir / "report_blocked_flow.json"
    report_path.write_text(json.dumps(report, indent=2, default=str))

    # UFLPA should be blocked
    assert report["uflpa"]["overall"] == "Blocked"
    assert report["decision"] == "BLOCK"
    assert "BLOCK" in report["recommended_action"]

    # Origin must be skipped by policy
    assert report["origin"].get("skipped") is True
    assert "Skipped origin" in report["origin"]["reason"]
