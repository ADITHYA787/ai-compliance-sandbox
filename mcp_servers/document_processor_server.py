from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from mcp.server.fastmcp import FastMCP

from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
from azure.core.credentials import AzureKeyCredential


# ==========================================================
# MCP server instance
# ==========================================================
document_processor_server = FastMCP(
    name="Document-Processor-Server",
    instructions="""
    This server exposes OCR and structured extraction tools for trade documents.
    - extract_document: Takes a list of PDF URIs (https:// or local file paths),
      runs Azure Document Intelligence prebuilt-invoice model, and returns
      structured JSON: line_items, parties, declared_origin, doc_quality.
    """,
)

# ==========================================================
# Azure config (from environment)
# ==========================================================
AZURE_ENDPOINT = os.getenv("AZURE_DOC_INTEL_ENDPOINT", "")
AZURE_KEY = os.getenv("AZURE_DOC_INTEL_KEY", "")

# Fields we require for a "complete" document
REQUIRED_FIELDS = ["line_items", "parties", "declared_origin"]


# ==========================================================
# Internal helpers
# ==========================================================
def _get_azure_client() -> DocumentIntelligenceClient:
    """Build and return an Azure Document Intelligence client."""
    if not AZURE_ENDPOINT or not AZURE_KEY:
        raise RuntimeError(
            "Environment variables AZURE_DOC_INTEL_ENDPOINT and "
            "AZURE_DOC_INTEL_KEY must be set."
        )
    return DocumentIntelligenceClient(
        endpoint=AZURE_ENDPOINT,
        credential=AzureKeyCredential(AZURE_KEY),
    )


def _safe_str(field: Any) -> str:
    """Safely get .content from an Azure DocumentField, or empty string."""
    if field is None:
        return ""
    return str(getattr(field, "content", "") or "")


def _safe_float(field: Any) -> float:
    """Safely get numeric value from an Azure DocumentField (number or currency)."""
    if field is None:
        return 0.0
    # currency type: field.value is a CurrencyValue object with .amount
    val = getattr(field, "value", None)
    if val is None:
        return 0.0
    if hasattr(val, "amount"):          # CurrencyValue
        return float(val.amount or 0.0)
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def _safe_conf(field: Any) -> float:
    """Safely get confidence score from an Azure DocumentField."""
    if field is None:
        return 0.0
    return float(getattr(field, "confidence", 0.0) or 0.0)


def _build_analyze_request(pdf_uri: str) -> AnalyzeDocumentRequest:
    """
    Azure accepts either:
      - url_source  → public/SAS HTTPS URL
      - bytes_source → base64-encoded bytes for local files
    """
    if pdf_uri.startswith("http://") or pdf_uri.startswith("https://"):
        return AnalyzeDocumentRequest(url_source=pdf_uri)

    # Local file path → read and encode as base64
    pdf_bytes = Path(pdf_uri).read_bytes()
    return AnalyzeDocumentRequest(bytes_source=base64.b64encode(pdf_bytes).decode())


def _extract_single(
    client: DocumentIntelligenceClient, pdf_uri: str
) -> Dict[str, Any]:
    """
    Analyze one PDF with Azure prebuilt-invoice model.
    Returns raw extracted fields before quality scoring.
    """
    request = _build_analyze_request(pdf_uri)

    poller = client.begin_analyze_document("prebuilt-invoice", request)
    result = poller.result()

    line_items: List[Dict[str, Any]] = []
    parties: Dict[str, str] = {}
    declared_origin: Optional[str] = None
    confidences: List[float] = []

    for doc in result.documents or []:
        fields = doc.fields or {}

        # ---- Parties ----
        vendor = fields.get("VendorName")
        if vendor:
            parties["exporter"] = _safe_str(vendor)
            confidences.append(_safe_conf(vendor))

        customer = fields.get("CustomerName")
        if customer:
            parties["importer"] = _safe_str(customer)
            confidences.append(_safe_conf(customer))

        ship_to = fields.get("ShipToAddress")
        if ship_to:
            parties["ship_to"] = _safe_str(ship_to)

        # ---- Declared origin ----
        # Azure prebuilt-invoice doesn't have a direct "CountryOfOrigin" field
        # but ShipFromAddress often carries it. We check multiple candidates.
        for origin_candidate in ["ShipFromAddress", "ShipFromCountryRegion", "CountryOfOrigin"]:
            field = fields.get(origin_candidate)
            if field and _safe_str(field):
                declared_origin = _safe_str(field)
                break

        # ---- Line items ----
        items_field = fields.get("Items")
        if items_field:
            item_list = getattr(items_field, "value", None) or []
            for item in item_list:
                # Each item is a DocumentField of type "object"
                item_fields = getattr(item, "value", {}) or {}

                desc_field = item_fields.get("Description")
                qty_field = item_fields.get("Quantity")
                unit_field = item_fields.get("UnitPrice")
                amount_field = item_fields.get("Amount")

                qty = _safe_float(qty_field)
                unit_price = _safe_float(unit_field)
                total = _safe_float(amount_field) or round(qty * unit_price, 4)

                li = {
                    "description": _safe_str(desc_field),
                    "qty": qty,
                    "unit_price": unit_price,
                    "total_price": total,
                }
                line_items.append(li)

                if desc_field:
                    confidences.append(_safe_conf(desc_field))

    return {
        "line_items": line_items,
        "parties": parties,
        "declared_origin": declared_origin,
        "_confidences": confidences,      # internal, stripped before returning to caller
    }


def _compute_doc_quality(extracted: Dict[str, Any]) -> Dict[str, Any]:
    """
    Score the extraction quality on a 0-1 scale.

    score = 0.5 * (avg Azure confidence) + 0.5 * (field completeness ratio)

    Missing required fields are flagged so the orchestrator can decide
    whether to retry ingestion or route to human review.
    """
    missing: List[str] = []

    if not extracted.get("line_items"):
        missing.append("line_items")
    if not extracted.get("parties"):
        missing.append("parties")
    if not extracted.get("declared_origin"):
        missing.append("declared_origin")

    confs = extracted.get("_confidences") or []
    avg_conf = sum(confs) / len(confs) if confs else 0.0

    completeness = 1.0 - (len(missing) / len(REQUIRED_FIELDS))
    score = round(0.5 * avg_conf + 0.5 * completeness, 4)

    return {"score": score, "missing_fields": missing}


# ==========================================================
# MCP tool
# ==========================================================
@document_processor_server.tool()
def extract_document(
    pdf_uris: List[str],
    shipment_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Extract structured trade document data from one or more PDF URIs.

    Accepts:
      pdf_uris     - list of HTTPS URLs or local file paths
      shipment_meta - optional dict; declared_origin/country_of_origin here
                      overrides whatever Azure extracts (useful when the
                      origin is on a separate certificate, not the invoice)

    Returns:
      line_items      - list of {description, qty, unit_price, total_price}
      parties         - {exporter, importer, ship_to}
      declared_origin - country string or null
      doc_quality     - {score: float 0-1, missing_fields: list[str]}
    """
    client = _get_azure_client()

    all_line_items: List[Dict[str, Any]] = []
    all_parties: Dict[str, str] = {}
    declared_origin: Optional[str] = None
    all_confidences: List[float] = []

    for uri in pdf_uris:
        extracted = _extract_single(client, uri)
        all_line_items.extend(extracted.get("line_items") or [])
        all_parties.update(extracted.get("parties") or {})
        all_confidences.extend(extracted.get("_confidences") or [])
        # Last non-null origin across PDFs wins (same logic as stacking a COO cert)
        if extracted.get("declared_origin"):
            declared_origin = extracted["declared_origin"]

    # Explicit shipment_meta overrides Azure extraction for declared_origin
    if shipment_meta:
        declared_origin = (
            shipment_meta.get("declared_origin")
            or shipment_meta.get("country_of_origin")
            or declared_origin
        )

    combined = {
        "line_items": all_line_items,
        "parties": all_parties,
        "declared_origin": declared_origin,
        "_confidences": all_confidences,
    }

    doc_quality = _compute_doc_quality(combined)
    combined.pop("_confidences")          # strip internal field before returning
    combined["doc_quality"] = doc_quality

    return combined


# ==========================================================
# Health check (same pattern as compliance_data_server)
# ==========================================================
@document_processor_server.tool()
def server_health() -> Dict[str, Any]:
    """Simple health check."""
    return {"ok": True, "server": "Document-Processor-Server"}


# ==========================================================
# Entrypoint (stdio MCP server)
# ==========================================================
if __name__ == "__main__":
    document_processor_server.run()