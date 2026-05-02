from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, TypedDict

from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.session import ClientSession
from langgraph.graph import END, StateGraph

# ---------------------------------------------------------------
# Project root (same pattern as compliance_screening_agent.py)
# ---------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_MCP_SERVER = os.getenv(
    "DOCUMENT_PROCESSOR_SCRIPT",
    str(PROJECT_ROOT / "mcp_servers" / "document_processor_server.py"),
)

REQUIRED_FIELDS = ["line_items", "parties", "declared_origin"]


# ---------------------------------------------------------------
# MCP stdio client (exact same pattern as compliance_screening_agent)
# ---------------------------------------------------------------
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
                data = (
                    {"text": getattr(result.content[0], "text", "")}
                    if result.content
                    else {}
                )

            if isinstance(data, dict) and "result" in data and isinstance(data["result"], dict):
                return data["result"]

            return data


# ---------------------------------------------------------------
# LangGraph State
# ---------------------------------------------------------------
class IngestionState(TypedDict, total=False):
    # Inputs
    pdf_uris: List[str]
    shipment_meta: Dict[str, Any]

    # Raw output from MCP tool
    raw_extraction: Dict[str, Any]

    # After validation
    line_items: List[Dict[str, Any]]
    parties: Dict[str, str]
    declared_origin: Optional[str]
    doc_quality: Dict[str, Any]
    validation_warnings: List[str]

    # Final report
    report: Dict[str, Any]


# ---------------------------------------------------------------
# Node 1 — extract_document
# Calls the document-processor MCP server
# ---------------------------------------------------------------
async def node_extract_document(state: IngestionState) -> IngestionState:
    pdf_uris = state.get("pdf_uris") or []
    shipment_meta = state.get("shipment_meta") or {}

    raw = await call_mcp_tool(
        "extract_document",
        {
            "pdf_uris": pdf_uris,
            "shipment_meta": shipment_meta,
        },
    )

    return {**state, "raw_extraction": raw}


# ---------------------------------------------------------------
# Node 2 — validate_extraction
# Checks required fields, flags warnings, keeps doc_quality score
# ---------------------------------------------------------------
def node_validate_extraction(state: IngestionState) -> IngestionState:
    raw = state.get("raw_extraction") or {}
    warnings: List[str] = []

    line_items: List[Dict[str, Any]] = raw.get("line_items") or []
    parties: Dict[str, str] = raw.get("parties") or {}
    declared_origin: Optional[str] = raw.get("declared_origin")
    doc_quality: Dict[str, Any] = raw.get("doc_quality") or {}

    # --- Validate line items ---
    if not line_items:
        warnings.append("line_items: nothing extracted from document")
    else:
        for i, item in enumerate(line_items):
            if not item.get("description"):
                warnings.append(f"line_items[{i}]: missing description")
            if not item.get("qty"):
                warnings.append(f"line_items[{i}]: missing quantity")
            if not item.get("unit_price"):
                warnings.append(f"line_items[{i}]: missing unit_price")

    # --- Validate parties ---
    if not parties.get("exporter"):
        warnings.append("parties: exporter not found")
    if not parties.get("importer"):
        warnings.append("parties: importer not found")

    # --- Validate declared origin ---
    if not declared_origin:
        warnings.append("declared_origin: country of origin not found")

    # Attach warnings to doc_quality
    # The score itself already came from Azure confidence + completeness
    doc_quality["warnings"] = warnings

    return {
        **state,
        "line_items": line_items,
        "parties": parties,
        "declared_origin": declared_origin,
        "doc_quality": doc_quality,
        "validation_warnings": warnings,
    }


# ---------------------------------------------------------------
# Node 3 — build_report
# Assembles the final clean output dict
# ---------------------------------------------------------------
def node_build_report(state: IngestionState) -> IngestionState:
    report = {
        "line_items": state.get("line_items") or [],
        "parties": state.get("parties") or {},
        "declared_origin": state.get("declared_origin"),
        "doc_quality": state.get("doc_quality") or {"score": 0.0, "missing_fields": []},
        "validation_warnings": state.get("validation_warnings") or [],
        "pdf_uris": state.get("pdf_uris") or [],
    }
    return {**state, "report": report}


# ---------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------
def build_ingestion_graph() -> Any:
    g = StateGraph(IngestionState)

    g.add_node("extract_document", node_extract_document)
    g.add_node("validate_extraction", node_validate_extraction)
    g.add_node("build_report", node_build_report)

    g.set_entry_point("extract_document")

    g.add_edge("extract_document", "validate_extraction")
    g.add_edge("validate_extraction", "build_report")
    g.add_edge("build_report", END)

    return g.compile()


# ---------------------------------------------------------------
# Public entrypoint — used by nodes.py
# ---------------------------------------------------------------
async def run_ingestion(
    pdf_uris: List[str],
    shipment_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    app = build_ingestion_graph()
    final_state = await app.ainvoke(
        {
            "pdf_uris": pdf_uris,
            "shipment_meta": shipment_meta or {},
        }
    )
    return final_state["report"]