from __future__ import annotations

from typing import Any, Dict, List, Optional

from qdrant_client import QdrantClient
from qdrant_client.http.models import FieldCondition, Filter, MatchText, MatchValue


def _f_title_part_filter(title: str = "19", part: str = "102") -> Filter:
    return Filter(
        must=[
            FieldCondition(key="title", match=MatchValue(value=str(title))),
            FieldCondition(key="part", match=MatchValue(value=str(part))),
        ]
    )


def _f_exact_section_filter(
    section: str, title: str = "19", part: str = "102"
) -> Filter:
    base = _f_title_part_filter(title=title, part=part)
    base.must.append(
        FieldCondition(key="section", match=MatchValue(value=str(section)))
    )
    return base


def _f_prefix_section_filter(
    section_prefix: str, title: str = "19", part: str = "102"
) -> Filter:
    """
    Qdrant doesn't have a native 'startswith' for payload fields.
    We'll do a best-effort text match on the payload value.

    This works if payload indexing supports match text; otherwise,
    you can fallback to scrolling title/part and filtering in Python.
    """
    base = _f_title_part_filter(title=title, part=part)
    base.must.append(
        FieldCondition(key="section", match=MatchText(text=str(section_prefix)))
    )
    return base


def fetch_ecfr_sections(
    client: QdrantClient,
    collection: str,
    sections: List[str],
    title: str = "19",
    part: str = "102",
    limit_per_section: int = 5,
) -> List[Dict[str, Any]]:
    """
    Fetch eCFR snippets for requested sections like ["102.21", "102.1"].

    Returns a list of snippet dicts:
      {
        "request": "102.21",
        "match_type": "exact" | "prefix" | "none",
        "snippets": [
          {"point_id":..., "title":..., "part":..., "section":..., "heading":..., "text":...}
        ]
      }
    """
    out: List[Dict[str, Any]] = []

    for sec in sections:
        sec = str(sec).strip()
        if not sec:
            continue

        # 1) Exact match attempt
        exact_points, _ = client.scroll(
            collection_name=collection,
            scroll_filter=_f_exact_section_filter(sec, title=title, part=part),
            limit=limit_per_section,
            with_payload=True,
            with_vectors=False,
        )

        # converting to dict
        def _to_snip(p) -> Dict[str, Any]:
            payload = p.payload or {}
            return {
                "point_id": p.id,
                "title": payload.get("title"),
                "part": payload.get("part"),
                "section": payload.get("section"),
                "subpart": payload.get("subpart"),
                "heading": payload.get("heading"),
                "citation": payload.get("citation"),
                "text": payload.get("text"),
                "snapshot_date": payload.get("snapshot_date"),
                "source": payload.get("source"),
                "path": payload.get("path"),
                "node_type": payload.get("node_type"),
            }

        if exact_points:
            out.append(
                {
                    "request": sec,
                    "match_type": "exact",
                    "snippets": [_to_snip(p) for p in exact_points],
                }
            )
            continue

        # 2) Prefix-ish match attempt (best-effort)
        prefix_points, _ = client.scroll(
            collection_name=collection,
            scroll_filter=_f_prefix_section_filter(sec, title=title, part=part),
            limit=limit_per_section,
            with_payload=True,
            with_vectors=False,
        )

        if prefix_points:
            out.append(
                {
                    "request": sec,
                    "match_type": "prefix",
                    "snippets": [_to_snip(p) for p in prefix_points],
                }
            )
            continue

        out.append({"request": sec, "match_type": "none", "snippets": []})

    return out


def fetch_ecfr_sections_simple(
    collection: str,
    sections: List[str],
    qdrant_url: str = "http://localhost:6333",
    title: str = "19",
    part: str = "102",
    limit_per_section: int = 5,
) -> List[Dict[str, Any]]:
    """
    Convenience wrapper: create client and fetch.
    """
    client = QdrantClient(url=qdrant_url)
    return fetch_ecfr_sections(
        client=client,
        collection=collection,
        sections=sections,
        title=title,
        part=part,
        limit_per_section=limit_per_section,
    )
