import os
# import sys
# from pathlib import Path
from typing import Any, Dict, List, Optional

from fastmcp import FastMCP

# Qdrant
from qdrant_client import QdrantClient
# from qdrant_client.models import FieldCondition, Filter, MatchValue

from compliance.ecfr_evidence import fetch_ecfr_sections_simple
from compliance.origin_determination import determine_textile_origin as _origin_impl

# Import existing tool logic
from compliance.uflpa_screening import uflpa_screen_from_bom as _uflpa_impl


# ROOT = Path(__file__).resolve().parents[1]
# if str(ROOT) not in sys.path:
#     sys.path.insert(0, str(ROOT))
    
    
# ==========================================================
# MCP server instance
# ==========================================================
compliance_data_server = FastMCP(
    name="Compliance-Data-Server",
    instructions="""
    This server exposes deterministic compliance tools for:
    - UFLPA supplier screening from BOM data
    - Textile origin determination based on product, BOM, and process steps
    - CFR evidence retrieval from Qdrant (for audit/proof)

    Tools expect JSON-serializable inputs:
    - product: dict with product metadata (sku, hs_code, manufacturing_location, etc.)
    - materials: list of dicts representing BOM lines (supplier_name, address, country_of_origin, value, etc.)
    - processes: optional list of dicts describing manufacturing steps (step_type, country, value_added, notes)
    """,
)

# ==========================================================
# Qdrant config
# ==========================================================
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
ECFR_COLLECTION = os.getenv("ECFR_COLLECTION", "us_ecfr_US-ECFR-2025-09-29")

_qdrant = QdrantClient(url=QDRANT_URL)


# for testing the server
@compliance_data_server.tool()
def server_health() -> Dict[str, Any]:
    """Simple health check used by tests/clients."""
    return {"ok": True, "server": "Compliance-Data-Server"}


@compliance_data_server.tool()
def server_tool_names() -> Dict[str, Any]:
    """Return the server tool names (stable and testable)."""
    return {
        "tools": [
            "server_health",
            "server_tool_names",
            "uflpa_screen_from_bom",
            "textile_origin_determination",
            "ecfr_evidence_for_sections",
        ]
    }


# ==========================================================
# 2) UFLPA tool wrapper
# ==========================================================
@compliance_data_server.tool()
def uflpa_screen_from_bom(
    product: Dict[str, Any],
    materials: List[Dict[str, Any]],
    processes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Screen BOM suppliers for UFLPA risk.
    """
    try:
        return _uflpa_impl(
            product_dict=product or {},
            materials_list=materials or [],
            processes_list=processes or [],
        )
    except Exception as e:
        raise RuntimeError(f"UFLPA screening failed: {e}")


# ==========================================================
# 3) Origin determination tool wrapper
# ==========================================================
@compliance_data_server.tool()
def textile_origin_determination(
    product: Dict[str, Any],
    materials: List[Dict[str, Any]],
    processes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Determine the origin of a textile product.
    """
    try:
        return _origin_impl(
            product_dict=product or {},
            materials_list=materials or [],
            processes_list=processes or [],
        )
    except Exception as e:
        raise RuntimeError(f"Textile origin determination failed: {e}")


# ==========================================================
# 4) CFR Evidence tool (Step 2: Proof)
# ==========================================================
@compliance_data_server.tool()
def ecfr_fetch_sections(
    sections: List[str],
    collection: Optional[str] = None,
    qdrant_url: Optional[str] = None,
    title: str = "19",
    part: str = "102",
    limit_per_section: int = 5,
) -> Dict[str, Any]:
    """
    Fetch eCFR evidence snippets from Qdrant for requested section IDs.

    Example:
      sections=["102.21", "102.1"]
    """

    collection_name = collection or os.getenv(
        "ECFR_COLLECTION", "us_ecfr_US-ECFR-2025-09-29"
    )
    url = qdrant_url or os.getenv("QDRANT_URL", "http://localhost:6333")

    evidence = fetch_ecfr_sections_simple(
        collection=collection_name,
        sections=sections,
        qdrant_url=url,
        title=title,
        part=part,
        limit_per_section=limit_per_section,
    )
    return {
        "collection": collection_name,
        "qdrant_url": url,
        "title": title,
        "part": part,
        "requests": sections,
        "evidence": evidence,
    }


# ==========================================================
# 5) Run as an MCP server (stdio / chosen transport)
# ==========================================================
if __name__ == "__main__":
    compliance_data_server.run()
