from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

# ===============================
# Data models (for clarity)
# ===============================


@dataclass
class Material:
    name: str
    country_of_origin: Optional[str] = None
    country: Optional[str] = None
    value: Optional[float] = None
    hs_code: Optional[str] = None
    supplier_name: Optional[str] = None
    extra: Dict[str, Any] = None

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Material":
        return Material(
            name=d.get("name", ""),
            country_of_origin=d.get("country_of_origin"),
            country=d.get("country"),
            value=d.get("value"),
            hs_code=d.get("hs_code"),
            supplier_name=d.get("supplier_name"),
            extra=d.get("extra") or {},
        )


@dataclass
class ProcessStep:
    step_type: str
    country: str
    value_added: Optional[float] = None
    notes: Optional[str] = None

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "ProcessStep":
        return ProcessStep(
            step_type=d.get("step_type", ""),
            country=d.get("country", ""),
            value_added=d.get("value_added"),
            notes=d.get("notes"),
        )


@dataclass
class Product:
    sku: Optional[str] = None
    description: Optional[str] = None
    hs_code: Optional[str] = None
    category: Optional[str] = None
    manufacturing_location: Optional[str] = None
    country_of_origin: Optional[str] = None
    country: Optional[str] = None
    extra: Dict[str, Any] = None

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Product":
        return Product(
            sku=d.get("sku"),
            description=d.get("description"),
            hs_code=d.get("hs_code"),
            category=d.get("category"),
            manufacturing_location=d.get("manufacturing_location"),
            country_of_origin=d.get("country_of_origin"),
            country=d.get("country"),
            extra=d.get("extra") or {},
        )


@dataclass
class OriginResult:
    origin_country: Optional[str]
    method: str
    reasoning: str

    # compliance traceability fields
    applied_rule_path: List[str]
    facts_used: Dict[str, Any]
    evidence_requests: List[str]

    debug: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ===============================
# Internal helper functions
# ===============================


def _normalize_country(country: Optional[str]) -> str:
    if not country:
        return ""
    return country.strip().lower()


def _get_manufacturing_country(product: Product) -> Optional[str]:
    return (
        product.manufacturing_location or product.country_of_origin or product.country
    )


def _hs_heading(product: Product) -> str:
    """
    Rough HS heading check (first 2 digits), ex: 61, 62 for apparel.
    """
    if not product.hs_code:
        return ""
    digits = "".join(ch for ch in product.hs_code if ch.isdigit())
    return digits[:2]


def is_wholly_obtained(
    product: Product,
    materials: List[Material],
    processes: Optional[List[ProcessStep]] = None,
) -> Tuple[bool, Optional[str], Dict[str, Any]]:
    debug: Dict[str, Any] = {}
    processes = processes or []

    mfg_country = _get_manufacturing_country(product)
    debug["manufacturing_country_raw"] = mfg_country

    if not mfg_country:
        debug["reason"] = "No manufacturing country found on product."
        return False, None, debug

    mfg_norm = _normalize_country(mfg_country)
    debug["manufacturing_country_normalized"] = mfg_norm

    # check that all process step countries match manufacturing country
    process_countries = []
    for step in processes:
        c_raw = step.country
        c_norm = _normalize_country(c_raw)
        process_countries.append(
            {
                "step_type": step.step_type,
                "country_raw": c_raw,
                "country_normalized": c_norm,
                "value_added": step.value_added,
            }
        )

        if c_norm and c_norm != mfg_norm:
            debug["reason"] = (
                "Found process step with country different than manufacturing country."
            )
            debug["mismatching_process_step"] = process_countries[-1]
            debug["all_process_countries"] = process_countries
            return False, None, debug

    debug["all_process_countries"] = process_countries

    # existing material checks
    if not materials:
        debug["reason"] = (
            "No materials provided; processes (if any) match manufacturing country. "
            "Treating as wholly obtained in manufacturing country."
        )
        return True, mfg_country, debug

    material_origins = []
    for mat in materials:
        origin = mat.country_of_origin or mat.country
        origin_norm = _normalize_country(origin)
        material_origins.append(
            {
                "material_name": mat.name,
                "origin_raw": origin,
                "origin_normalized": origin_norm,
            }
        )
        if origin_norm and origin_norm != mfg_norm:
            debug["reason"] = (
                "Found material with different origin than manufacturing country."
            )
            debug["mismatching_material"] = material_origins[-1]
            debug["all_material_origins"] = material_origins
            return False, None, debug

    debug["reason"] = (
        "All materials and all process steps share same country as manufacturing country."
    )
    debug["all_material_origins"] = material_origins
    return True, mfg_country, debug


def _group_value_by_country(processes: List[ProcessStep]) -> Dict[str, float]:
    totals: Dict[str, float] = {}
    for step in processes:
        if step.value_added is None:
            continue
        c_norm = _normalize_country(step.country)
        if not c_norm:
            continue
        totals[c_norm] = totals.get(c_norm, 0.0) + float(step.value_added)
    return totals


def _find_cut_and_sew_country(
    processes: List[ProcessStep],
) -> Tuple[Optional[str], Dict[str, Any]]:
    """
    Textile-focused heuristic:
    Prefer country where cut_and_sew occurs.
    """
    debug: Dict[str, Any] = {}
    cut_sew_keywords = {"cut_and_sew", "sew_garment", "full_garment_assembly"}
    cut_sew_steps = [p for p in processes if p.step_type in cut_sew_keywords]

    debug["cut_sew_steps"] = [asdict(p) for p in cut_sew_steps]

    if not cut_sew_steps:
        debug["reason"] = "No cut_and_sew-like step found."
        return None, debug

    # If multiple countries, pick max value_added
    totals: Dict[str, float] = {}
    for step in cut_sew_steps:
        c_norm = _normalize_country(step.country)
        if not c_norm:
            continue
        totals[c_norm] = totals.get(c_norm, 0.0) + float(step.value_added or 0.0)

    debug["cut_sew_value_by_country"] = totals

    if not totals:
        # return first raw if nothing numeric
        debug["reason"] = (
            "cut_and_sew steps present but no value_added; returning first cut_and_sew country."
        )
        return cut_sew_steps[0].country, debug

    winner_norm = max(totals, key=totals.get)
    for step in cut_sew_steps:
        if _normalize_country(step.country) == winner_norm:
            debug["reason"] = "Selected cut_and_sew country with highest value_added."
            return step.country, debug

    debug["reason"] = "Could not map cut_and_sew winner norm back to original."
    return None, debug


def _find_primary_processing_country(
    processes: List[ProcessStep],
) -> Tuple[Optional[str], Dict[str, Any]]:
    """
    Fallback processing heuristic: max total value_added by country.
    """
    debug: Dict[str, Any] = {"processes_raw": [asdict(p) for p in processes]}
    totals_all = _group_value_by_country(processes)
    debug["value_by_country_all_steps"] = totals_all

    if not totals_all:
        debug["reason"] = "No usable value_added totals across processes."
        return None, debug

    winner_norm = max(totals_all, key=totals_all.get)
    for step in processes:
        if _normalize_country(step.country) == winner_norm:
            debug["reason"] = (
                "Selected country with highest total value_added across processes."
            )
            return step.country, debug

    debug["reason"] = "Could not map winner norm back to original."
    return None, debug


# ===============================
# Public API: TOOL
# ===============================


def determine_textile_origin(
    product_dict: Dict[str, Any],
    materials_list: List[Dict[str, Any]],
    processes_list: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Deterministic origin decision (v0 heuristic) + traceability fields for Step 2 evidence retrieval.

    Output includes:
      - origin_country
      - applied_rule_path (strings that look like citations)
      - facts_used
      - evidence_requests (eCFR section IDs like "102.21", "102.1")
    """
    product = Product.from_dict(product_dict or {})
    materials = [Material.from_dict(m) for m in (materials_list or [])]
    processes = [ProcessStep.from_dict(p) for p in (processes_list or [])]

    debug_all: Dict[str, Any] = {
        "product": asdict(product),
        "materials": [asdict(m) for m in materials],
        "processes": [asdict(p) for p in processes],
    }

    # We request these by default when we make a textile origin decision.
    # (Later we can narrow this down to only specific paragraphs based on the rule path)
    default_evidence = ["102.21", "102.1"]

    hs2 = _hs_heading(product)
    mfg_country = _get_manufacturing_country(product)

    # Step 1: wholly obtained
    wholly, wholly_country, debug_wholly = is_wholly_obtained(product, materials)
    debug_all["step_1_wholly_obtained"] = debug_wholly

    if wholly and wholly_country:
        return OriginResult(
            origin_country=wholly_country,
            method="wholly_obtained",
            reasoning=(
                "All materials match the manufacturing country (or no materials were provided). "
                "Treated as wholly obtained."
            ),
            applied_rule_path=[
                # Traceability string (not full legal implementation yet)
                "19 CFR 102.21(c)(1) (trace marker - wholly obtained style decision)"
            ],
            facts_used={
                "manufacturing_country": mfg_country,
                "materials_count": len(materials),
                "materials_origins": [
                    (m.name, m.country_of_origin or m.country) for m in materials
                ],
            },
            evidence_requests=default_evidence,
            debug=debug_all,
        ).to_dict()

    # Step 2: for apparel-like HS headings, prefer cut & sew country
    if processes:
        cut_country, debug_cut = _find_cut_and_sew_country(processes)
        debug_all["step_2_cut_and_sew"] = debug_cut

        if cut_country:
            return OriginResult(
                origin_country=cut_country,
                method="cut_and_sew_primary_country",
                reasoning=(
                    "Not wholly obtained. Origin approximated by the country where final assembly "
                    "(cut & sew) occurs."
                ),
                applied_rule_path=[
                    # Traceability string
                    "19 CFR 102.21(c)(4) (trace marker - final assembly heuristic)",
                ],
                facts_used={
                    "hs_heading_2": hs2,
                    "manufacturing_country": mfg_country,
                    "chosen_step_type": "cut_and_sew",
                    "chosen_country": cut_country,
                    "cut_and_sew_steps": [
                        asdict(p) for p in processes if p.step_type == "cut_and_sew"
                    ],
                },
                evidence_requests=default_evidence,
                debug=debug_all,
            ).to_dict()

        # Step 2b: fallback to max value_added country
        primary_country, debug_primary = _find_primary_processing_country(processes)
        debug_all["step_2b_primary_processing_country"] = debug_primary

        if primary_country:
            return OriginResult(
                origin_country=primary_country,
                method="max_value_added_country",
                reasoning=(
                    "Not wholly obtained. No cut & sew step found; origin approximated by the country "
                    "with the highest total value_added across process steps."
                ),
                applied_rule_path=[
                    "19 CFR 102.21 (trace marker - processing heuristic fallback)",
                ],
                facts_used={
                    "hs_heading_2": hs2,
                    "manufacturing_country": mfg_country,
                    "value_added_by_country": _group_value_by_country(processes),
                    "chosen_country": primary_country,
                },
                evidence_requests=default_evidence,
                debug=debug_all,
            ).to_dict()

    # Step 3: fallback to manufacturing
    debug_all["fallback_manufacturing_country"] = {
        "manufacturing_country_raw": mfg_country
    }

    if mfg_country:
        return OriginResult(
            origin_country=mfg_country,
            method="fallback_manufacturing_country",
            reasoning=(
                "Not wholly obtained and could not infer a primary processing country. "
                "Falling back to manufacturing location as best-effort."
            ),
            applied_rule_path=[
                "19 CFR 102.21 (trace marker - fallback to manufacturing country)",
            ],
            facts_used={
                "manufacturing_country": mfg_country,
                "processes_count": len(processes),
                "materials_count": len(materials),
            },
            evidence_requests=default_evidence,
            debug=debug_all,
        ).to_dict()

    # Step 4: undetermined
    return OriginResult(
        origin_country=None,
        method="undetermined",
        reasoning="Could not determine origin: missing manufacturing country and no usable process data.",
        applied_rule_path=[],
        facts_used={
            "manufacturing_country": None,
            "materials_count": len(materials),
            "processes_count": len(processes),
        },
        evidence_requests=[],
        debug=debug_all,
    ).to_dict()
