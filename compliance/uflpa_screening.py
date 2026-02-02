from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Literal, Any, Dict, Optional, Tuple

from rapidfuzz import fuzz

# from compliance.models import EntityScreeningResult

from pydantic import BaseModel, Field


class EntityScreeningResult(BaseModel):
    entity_name: str
    entity_address: str
    normalized_name: str
    match_found: bool
    confidence_score: float  # 0.0–1.0
    matched_list_entity: Optional[str] = None
    match_type: Literal["exact", "fuzzy", "partial", "none"]

    location_risk: Literal["Clear", "Adjacent Region", "High-Risk Region", "Xinjiang"]
    location_risk_keywords: List[str] = Field(default_factory=list)

    risk_level: Literal["Clear", "Review", "High Risk", "Blocked"]
    reasoning: str
    recommended_action: str
    screening_timestamp: datetime

# ==========================================================
# Keyword sets for geographic risk
# ==========================================================
PRIMARY_KEYWORDS = {"xinjiang", "xuar", "east turkestan"}
SECONDARY_KEYWORDS = {
    "urumqi",
    "kashgar",
    "hotan",
    "aksu",
    "korla",
    "turpan",
    "ili",
    "tacheng",
}
ADJACENT_KEYWORDS = {"gansu", "qinghai"}

# ==========================================================
# Corporate suffixes to strip during normalization
# ==========================================================
CORPORATE_SUFFIXES = {
    "corp",
    "corporation",
    "co",
    "co.",
    "co , ltd",
    "co., ltd",
    "ltd",
    "limited",
    "inc",
    "llc",
}

# ==========================================================
# Generic / high-frequency tokens that cause false positives
# We do NOT remove these from the stored normalized_name (audit),
# but we can remove them for matching (precision).
# ==========================================================
GENERIC_TOKENS = {
    "cotton",
    "textile",
    "textiles",
    "mill",
    "mills",
    "trading",
    "trade",
    "chemical",
    "chemicals",
    "thread",
    "threads",
    "yarn",
    "fabric",
    "company",
    "group",
    "industrial",
    "industry",
    "manufacturing",
    "development",
    "economic",
    "and",
    "of",
    "the",
}


# ==========================================================
# Normalization helpers
# ==========================================================
def normalize_name(name: str) -> str:
    """Lowercase, ascii-fold, remove corporate suffixes and punctuation."""
    folded = (
        unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    )
    lowered = folded.lower()

    # Remove common suffixes
    pattern = r"\b(" + "|".join(re.escape(s) for s in CORPORATE_SUFFIXES) + r")\b"
    no_suffix = re.sub(pattern, " ", lowered)

    # Drop punctuation to spaces
    no_punct = re.sub(r"[^a-z0-9\s]", " ", no_suffix)

    cleaned = re.sub(r"\s+", " ", no_punct).strip()
    return cleaned


def _normalize_for_matching(normalized_name: str) -> str:
    """
    More aggressive normalization ONLY for similarity scoring.
    Removes generic tokens that create many false positives.
    """
    tokens = [
        t for t in (normalized_name or "").split() if t and t not in GENERIC_TOKENS
    ]
    return " ".join(tokens).strip()


def _match_type(score: int, full_score: int, token_score: int) -> str:
    if score == 100:
        return "exact"
    # if the best score came from full ratio, call it partial-ish
    # (this is just a label - not critical)
    return "partial" if score == full_score else "fuzzy"


# ==========================================================
# Location risk
# ==========================================================
def location_risk(address: str) -> Tuple[str, List[str]]:
    """Return (level, keywords_hit)."""
    addr = (address or "").lower()
    hits: List[str] = []

    for word in PRIMARY_KEYWORDS:
        if word in addr:
            hits.append(word)
    if hits:
        return "Xinjiang", hits

    for word in SECONDARY_KEYWORDS:
        if word in addr:
            hits.append(word)
    if hits:
        return "High-Risk Region", hits

    for word in ADJACENT_KEYWORDS:
        if word in addr:
            hits.append(word)
    if hits:
        return "Adjacent Region", hits

    return "Clear", []


# ==========================================================
# Screening service
# ==========================================================
class UflpaScreeningService:
    def __init__(self, list_path: Path):
        self.entries = self._load_entries(list_path)

    @staticmethod
    def _load_entries(list_path: Path) -> List[Dict[str, str]]:
        # data = json.loads(list_path.read_text())
        # entries: List[Dict[str, str]] = []
        
        if not list_path.exists():
            return []

        try:
            data = json.loads(list_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []

        entries: List[Dict[str, str]] = []

        for item in data:
            base_name = item.get("name", "")
            aliases = item.get("aliases", []) or []
            all_names = [base_name] + aliases

            for nm in all_names:
                entries.append(
                    {
                        "raw_name": base_name,
                        "normalized": normalize_name(nm),  # stored normalized for audit
                        "match_norm": _normalize_for_matching(
                            normalize_name(nm)
                        ),  # used for scoring
                    }
                )

        return entries

    def _best_match(self, normalized_query: str) -> Tuple[int, int, str, str]:
        """
        Returns:
          (strong_score, weak_score, matched_raw_name, match_type)

        strong_score uses robust name similarity:
          - ratio
          - token_set_ratio
          - token_sort_ratio

        weak_score uses partial_ratio (substring-like),
        used ONLY as a weak signal for review.
        """
        best_strong = -1
        best_weak = -1
        best_name: Optional[str] = None
        best_type = "none"

        # Keep audit normalized name, but use match-normalized for scoring
        query_match = _normalize_for_matching(normalized_query) or normalized_query

        for entry in self.entries:
            list_match = entry.get("match_norm") or entry["normalized"]

            full = fuzz.ratio(query_match, list_match)
            token_set = fuzz.token_set_ratio(query_match, list_match)
            token_sort = fuzz.token_sort_ratio(query_match, list_match)
            partial = fuzz.partial_ratio(query_match, list_match)

            strong = max(full, token_set, token_sort)
            weak = partial

            # Choose the "best" candidate primarily by strong score
            if strong > best_strong or (strong == best_strong and weak > best_weak):
                best_strong = strong
                best_weak = weak
                best_name = entry["raw_name"]
                best_type = _match_type(strong, full, max(token_set, token_sort))

        if best_strong < 0:
            return 0, 0, "", "none"

        return int(best_strong), int(best_weak), best_name or "", best_type

    def _risk_from_scores(
        self, strong_score: int, weak_score: int, loc_level: str, address: str
    ) -> Tuple[str, str]:
        """
        Updated risk policy to reduce false positives.

        BLOCKED only when:
          - Xinjiang location is detected, OR
          - extremely strong name match (near-exact) using strong_score

        HIGH RISK when:
          - strong_score is very high (>= 90), OR
          - high-risk region hit

        REVIEW when:
          - moderate strong_score, OR
          - high weak_score (partial match), OR
          - adjacent region
        """
        addr = (address or "").lower()

        # 1) Absolute block: Xinjiang signals
        if loc_level == "Xinjiang":
            return "Blocked", "BLOCK SHIPMENT - UFLPA risk"

        # 2) Block only on near-exact strong match
        if strong_score >= 97:
            return "Blocked", "BLOCK SHIPMENT - UFLPA risk"

        # 3) High risk
        if (
            strong_score >= 90
            or loc_level == "High-Risk Region"
            or ("china" in addr and "," not in addr)  # vague China-only address
        ):
            return "High Risk", "REQUEST ADDITIONAL DOCUMENTATION"

        # 4) Review (weak signal)
        if strong_score >= 80 or weak_score >= 90 or loc_level == "Adjacent Region":
            return "Review", "PROCEED WITH CAUTION"

        # 5) Clear
        return "Clear", "CLEAR TO PROCEED"

    def screen_entity(
        self, entity_name: str, entity_address: str = ""
    ) -> EntityScreeningResult:
        """
        Screen a single entity name/address against the UFLPA entity list.

        NOTE:
          - match_found is a "candidate match exists" flag, not a final decision.
          - risk_level is your operational decision bucket.
        """
        normalized_audit = normalize_name(entity_name)  # keep for audit trail
        strong_score, weak_score, matched_name, match_type = self._best_match(
            normalized_audit
        )
        loc_level, loc_hits = location_risk(entity_address)
        risk_level, recommended_action = self._risk_from_scores(
            strong_score, weak_score, loc_level, entity_address
        )

        # Candidate match threshold:
        # Use strong_score primarily; weak_score can be a secondary.
        match_found = (strong_score >= 80) or (weak_score >= 90)
        effective_type = match_type if match_found else "none"

        reasoning = (
            f"strong_score={strong_score}, weak_score={weak_score} vs UFLPA list entity '{matched_name or 'none'}'; "
            f"address flags: {loc_hits or 'none'}; location risk: {loc_level}"
        )

        return EntityScreeningResult(
            entity_name=entity_name,
            entity_address=entity_address,
            normalized_name=normalized_audit,
            match_found=match_found,
            confidence_score=strong_score / 100.0,
            matched_list_entity=matched_name if match_found else None,
            match_type=effective_type,
            location_risk=loc_level,
            location_risk_keywords=loc_hits,
            risk_level=risk_level,
            reasoning=reasoning,
            recommended_action=recommended_action,
            screening_timestamp=datetime.now(timezone.utc),
        )

    def screen_supply_chain(
        self, supply_chain_entities: List[Dict[str, str]]
    ) -> List[EntityScreeningResult]:
        """Synchronous; CPU-light list processing."""
        return [
            self.screen_entity(item.get("name", ""), item.get("address", ""))
            for item in supply_chain_entities
        ]


# =====================================================
# Public API: UFLPA TOOL that matches origin tool input
# =====================================================

_UFLPA_LIST_PATH = Path("snapshots/us/uflpa/entity_list.json")
_UFLPA_SERVICE = UflpaScreeningService(list_path=_UFLPA_LIST_PATH)
# _UFLPA_SERVICE = None
# _UFLPA_LIST_PATH = Path("snapshots/us/uflpa/entity_list.json")

_UFLPA_FALLBACK = [
    {"name": "Hez Cotton Trading Group", "aliases": ["Hez Cotton Trade Group"]},
]

def get_uflpa_service():
    # global _UFLPA_SERVICE
    # if _UFLPA_SERVICE is None:
    #     entries = []
    #     try:
    #         if _UFLPA_LIST_PATH.exists():
    #             entries = json.loads(_UFLPA_LIST_PATH.read_text(encoding="utf-8"))
    #     except Exception:
    #         entries = []

    #     if not entries:
    #         entries = _UFLPA_FALLBACK

    #     _UFLPA_SERVICE = UflpaScreeningService(entries=entries)
    # return _UFLPA_SERVICE
    global _UFLPA_SERVICE
    if _UFLPA_SERVICE is None:
        _UFLPA_SERVICE = UflpaScreeningService(list_path=_UFLPA_LIST_PATH)
    return _UFLPA_SERVICE


def _screening_result_to_dict(res: EntityScreeningResult) -> Dict[str, Any]:
    """Normalize EntityScreeningResult → plain dict for JSON / LangGraph."""
    if hasattr(res, "model_dump"):
        return res.model_dump()
    if hasattr(res, "dict"):
        return res.dict()
    if hasattr(res, "to_dict"):
        return res.to_dict()
    return res.__dict__


def uflpa_screen_from_bom(
    product_dict: Dict[str, Any],
    materials_list: List[Dict[str, Any]],
    processes_list: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    TOOL: Screen the BOM suppliers for UFLPA risk.
    Input signature intentionally matches textile_origin_determination tool.

    Returns:
      {
        "entities": [ { "name": ..., "address": ... }, ... ],
        "results": [ <EntityScreeningResult-as-dict>, ... ]
      }
    """
    entities: List[Dict[str, str]] = []
    seen_keys = set()

    for mat in materials_list:
        supplier_name = (
            mat.get("supplier_name")
            or mat.get("supplier")
            or mat.get("vendor_name")
            or ""
        )
        if not supplier_name:
            continue

        address = (
            mat.get("supplier_address")
            or mat.get("supplier_location")
            or mat.get("address")
            or mat.get("country_of_origin")
            or mat.get("country")
            or ""
        )

        key = (supplier_name.strip().lower(), address.strip().lower())
        if key in seen_keys:
            continue
        seen_keys.add(key)

        entities.append({"name": supplier_name, "address": address})

    # results_objs = _UFLPA_SERVICE.screen_supply_chain(entities)
    results_objs = get_uflpa_service().screen_supply_chain(entities)
    results = [_screening_result_to_dict(r) for r in results_objs]

    return {"entities": entities, "results": results}


# def uflpa_screen_from_bom(
#     product_dict: Dict[str, Any],
#     materials_list: List[Dict[str, Any]],
#     processes_list: Optional[List[Dict[str, Any]]] = None,
# ) -> Dict[str, Any]:
#     entities: List[Dict[str, str]] = []
#     seen_keys = set()

#     for mat in materials_list:
#         supplier_name = (
#             mat.get("supplier_name")
#             or mat.get("supplier")
#             or mat.get("vendor_name")
#             or ""
#         )
#         if not supplier_name:
#             continue

#         address = (
#             mat.get("supplier_address")
#             or mat.get("supplier_location")
#             or mat.get("address")
#             or mat.get("country_of_origin")
#             or mat.get("country")
#             or ""
#         )

#         key = (supplier_name.strip().lower(), address.strip().lower())
#         if key in seen_keys:
#             continue
#         seen_keys.add(key)

#         entities.append({"name": supplier_name, "address": address})

#     service = get_uflpa_service()  
#     results_objs = service.screen_supply_chain(entities)
#     results = [_screening_result_to_dict(r) for r in results_objs]

#     return {"entities": entities, "results": results}
