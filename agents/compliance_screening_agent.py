from __future__ import annotations

import os
import sys
from pathlib import Path
# from dataclasses import dataclass
from typing import Any, Dict, List, TypedDict

# from fastmcp import Client
# from fastmcp.client.transports import StdioTransport
import json
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.session import ClientSession
from langgraph.graph import END, StateGraph

# DEFAULT_MCP_SERVER = os.getenv(
#     "MCP_SERVER_SCRIPT", "mcp_servers/compliance_data_server.py"
# )
# --- Project root (repo root) ---
PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_MCP_SERVER = os.getenv(
    "MCP_SERVER_SCRIPT",
    str(PROJECT_ROOT / "mcp_servers" / "compliance_data_server.py"),
)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
UFLPA_ORDER = {"Clear": 0, "Review": 1, "High Risk": 2, "Blocked": 3}


def _overall_uflpa_level(uflpa_payload: Dict[str, Any]) -> str:
    """
    uflpa_payload shape:
      {
        "entities": [...],
        "results": [
          { "risk_level": "Clear|Review|High Risk|Blocked", ...},
          ...
        ]
      }
    Overall = max risk across entities.
    """
    results = (uflpa_payload or {}).get("results") or []
    if not results:
        return "Clear"
    levels = [r.get("risk_level", "Clear") for r in results]
    # max by severity
    return max(levels, key=lambda x: UFLPA_ORDER.get(x, 0))


def _safe_list(x: Any) -> List[Any]:
    return x if isinstance(x, list) else []


# ---------------------------------------------------------------------
# MCP call wrapper
# ---------------------------------------------------------------------
# def _build_transport(server_script: str) -> StdioTransport:
#     # Start from current env, because stdio transport won't automatically inherit shell env.
#     env = dict(os.environ)

#     # Ensure the server subprocess can import your local modules like `compliance.*`
#     env["PYTHONPATH"] = str(PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")

#     return StdioTransport(
#         command=sys.executable,          # use same interpreter as tests/agent
#         args=[server_script],
#         cwd=str(PROJECT_ROOT),           # make repo root the working directory
#         env=env,
#         keep_alive=False,                # recommended for tests to avoid cross-test state
#     )


# async def call_mcp_tool(
#     tool_name: str,
#     args: Dict[str, Any],
#     server_script: str = DEFAULT_MCP_SERVER,
# ) -> Dict[str, Any]:
#     transport = _build_transport(server_script)
#     client = Client(transport)

#     async with client:
#         res = await client.call_tool(tool_name, args)
#         return res.data
    

# ---------------------------------------------------------------------
# MCP call wrapper (MCP SDK stdio client)
# ---------------------------------------------------------------------
def _build_server_params(server_script: str) -> StdioServerParameters:
    env = dict(os.environ)

    # Ensure the server subprocess can import your local modules like `compliance.*`
    env["PYTHONPATH"] = str(PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")

    return StdioServerParameters(
        command=sys.executable,      # same interpreter as tests/agent
        args=[server_script],
        cwd=str(PROJECT_ROOT),       # repo root as working directory
        env=env,
    )

def _server_params(server_script: str) -> StdioServerParameters:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return StdioServerParameters(
        command=sys.executable,
        args=[server_script],
        cwd=str(PROJECT_ROOT),
        env=env,
    )

async def call_mcp_tool(
    tool_name: str,
    args: Dict[str, Any],
    server_script: str = DEFAULT_MCP_SERVER,
) -> Dict[str, Any]:
    server_params = _server_params(server_script)

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, args)

            if result.structuredContent is not None:
                data = result.structuredContent
            else:
                
                data = {"text": getattr(result.content[0], "text", "")} if result.content else {}

            if isinstance(data, dict) and "result" in data and isinstance(data["result"], dict):
                return data["result"]

            return data


# async def call_mcp_tool(
#     tool_name: str,
#     args: Dict[str, Any],
#     server_script: str = DEFAULT_MCP_SERVER,
# ) -> Dict[str, Any]:
#     server_params = _build_server_params(server_script)

#     async with stdio_client(server_params) as (read, write):
#         async with ClientSession(read, write) as session:
#             await session.initialize()
#             result = await session.call_tool(tool_name, args)

#             # Prefer structured content if the server provides it
#             structured = getattr(result, "structuredContent", None)
#             if structured is not None:
#                 return structured

#             # Otherwise parse text payload (some servers return JSON-as-text)
#             if result.content and hasattr(result.content[0], "text"):
#                 txt = result.content[0].text
#                 try:
#                     return json.loads(txt)
#                 except json.JSONDecodeError:
#                     return {"text": txt}

#             return {}



# ---------------------------------------------------------------------
# LangGraph State
# ---------------------------------------------------------------------
class ComplianceState(TypedDict, total=False):
    payload: Dict[str, Any]  # input

    uflpa: Dict[str, Any]  # uflpa tool
    uflpa_overall: str  # decision from the uflpa tool

    origin: Dict[str, Any]  # origin tool
    evidence_requests: List[str]
    ecfr_evidence: Dict[str, Any]  # qdrant search tool

    report: Dict[str, Any]  # final output


# ---------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------
async def node_call_uflpa(state: ComplianceState) -> ComplianceState:
    payload = state["payload"]

    uflpa = await call_mcp_tool("uflpa_screen_from_bom", payload)
    overall = _overall_uflpa_level(uflpa)

    return {
        **state,
        "uflpa": uflpa,
        "uflpa_overall": overall,
    }


def route_after_uflpa(state: ComplianceState) -> str:
    # Gate
    if state.get("uflpa_overall") == "Blocked":
        return "build_report_blocked"
    return "call_origin"


async def node_call_origin(state: ComplianceState) -> ComplianceState:
    payload = state["payload"]

    origin = await call_mcp_tool("textile_origin_determination", payload)

    evidence_requests = _safe_list(origin.get("evidence_requests"))

    return {
        **state,
        "origin": origin,
        "evidence_requests": evidence_requests,
    }


def route_after_origin(state: ComplianceState) -> str:
    # If there are evidence requests, fetch them
    if state.get("evidence_requests"):
        return "fetch_ecfr_evidence"
    return "build_report_not_blocked"


async def node_fetch_ecfr_evidence(state: ComplianceState) -> ComplianceState:
    """
    Calls server tool: ecfr_fetch_sections(sections=[...])
    """
    sections = state.get("evidence_requests") or []

    ecfr = await call_mcp_tool("ecfr_fetch_sections", {"sections": sections})

    return {
        **state,
        "ecfr_evidence": ecfr,
    }


def node_build_report_blocked(state: ComplianceState) -> ComplianceState:
    payload = state["payload"]
    report = {
        "input": payload,
        "decision": "BLOCK",
        "gate": "Blocked",
        "uflpa": {
            "overall": state.get("uflpa_overall"),
            "details": state.get("uflpa"),
        },
        "origin": {
            "skipped": True,
            "reason": "Skipped origin: UFLPA overall risk is Blocked. Origin determination not executed.",
        },
        "evidence": {
            "skipped": True,
            "reason": "Origin skipped -> no evidence requests.",
        },
    }
    return {**state, "report": report}


def node_build_report_not_blocked(state: ComplianceState) -> ComplianceState:
    payload = state["payload"]

    origin = state.get("origin") or {}
    evidence_requests = state.get("evidence_requests") or []
    ecfr = state.get("ecfr_evidence")

    # ---- Normalize origin.method to stable schema ----
    METHOD_NORMALIZATION = {
        "cut_and_sew_primary_country": "textile_processing_primary_country",
        "fabric_making_primary_country": "textile_processing_primary_country",
        "dye_finish_primary_country": "textile_processing_primary_country",
    }

    method = origin.get("method")
    origin["method"] = METHOD_NORMALIZATION.get(method, method)

    gate = state.get("uflpa_overall", "Clear")
    decision = "PROCEED" if gate == "Clear" else "REVIEW"

    report = {
        "input": payload,
        "decision": decision,
        "gate": gate,
        "uflpa": {
            "overall": gate,
            "details": state.get("uflpa"),
        },
        "origin": origin,
        "evidence": {
            "requests": evidence_requests,
            "ecfr": ecfr or {"note": "No evidence fetched (no evidence_requests)."},
        },
    }

    return {**state, "report": report}


# ---------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------
def build_compliance_graph() -> Any:
    g = StateGraph(ComplianceState)

    g.add_node("call_uflpa", node_call_uflpa)
    g.add_node("call_origin", node_call_origin)
    g.add_node("fetch_ecfr_evidence", node_fetch_ecfr_evidence)
    g.add_node("build_report_blocked", node_build_report_blocked)
    g.add_node("build_report_not_blocked", node_build_report_not_blocked)

    g.set_entry_point("call_uflpa")

    g.add_conditional_edges(
        "call_uflpa",
        route_after_uflpa,
        {
            "build_report_blocked": "build_report_blocked",
            "call_origin": "call_origin",
        },
    )

    g.add_conditional_edges(
        "call_origin",
        route_after_origin,
        {
            "fetch_ecfr_evidence": "fetch_ecfr_evidence",
            "build_report_not_blocked": "build_report_not_blocked",
        },
    )

    g.add_edge("fetch_ecfr_evidence", "build_report_not_blocked")

    g.add_edge("build_report_blocked", END)
    g.add_edge("build_report_not_blocked", END)

    return g.compile()


# ---------------------------------------------------------------------
# Public entrypoint used by tests / app
# ---------------------------------------------------------------------
async def run_compliance(payload: Dict[str, Any]) -> Dict[str, Any]:
    app = build_compliance_graph()
    final_state = await app.ainvoke({"payload": payload})

    report = final_state["report"]

    # ---- Convenience aliases for stable schema ----
    details = report.get("uflpa", {}).get("details", {}) or {}

    # 1) suppliers_screened (for tests + UI)
    if "uflpa" in report and "suppliers_screened" not in report["uflpa"]:
        report["uflpa"]["suppliers_screened"] = details.get("entities", [])

    # 2) recommended_action (top-level)
    if "recommended_action" not in report:
        if report.get("decision") == "BLOCK":
            report["recommended_action"] = "BLOCK SHIPMENT - UFLPA risk"
        elif report.get("decision") == "REVIEW":
            report["recommended_action"] = (
                "HUMAN REVIEW REQUIRED - verify supplier chain and evidence"
            )
        else:
            report["recommended_action"] = "PROCEED - no UFLPA block found"

    return report
