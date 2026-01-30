import pathlib

import pytest

from compliance.uflpa_screening import (
    UflpaScreeningService,
    location_risk,
    normalize_name,
    uflpa_screen_from_bom,
)


@pytest.fixture(scope="session")
def sample_service():
    list_path = pathlib.Path("snapshots/us/uflpa/entity_list.json")
    return UflpaScreeningService(list_path)


# ------------------------------
# Low-level helper behavior
# ------------------------------


def test_normalize_strips_suffixes():
    assert normalize_name("ABC Textiles Corp., Ltd.") == "abc textiles"


def test_location_risk_primary():
    level, hits = location_risk("123 Main St, Xinjiang, China")
    assert level == "Xinjiang"
    assert "xinjiang" in hits


# ------------------------------
# Direct service tests
# ------------------------------


def test_block_on_exact_match(sample_service):
    result = sample_service.screen_entity(
        "Xinjiang Production and Construction Corps",
        "Urumqi, China",
    )
    assert result.risk_level == "Blocked"
    assert result.match_found is True
    assert result.match_type in {"exact", "fuzzy", "partial"}


def test_high_risk_partial_match(sample_service):
    result = sample_service.screen_entity(
        "Xinjiang Cotton Co",
        "Beijing, China",
    )
    # Depending on thresholds, this could be High Risk or Blocked
    assert result.risk_level in {"High Risk", "Blocked"}
    assert result.match_found is True


def test_address_driven_high_risk(sample_service):
    result = sample_service.screen_entity(
        "Acme Trading",
        "Kashgar, China",
    )
    assert result.risk_level in {"High Risk", "Blocked"}
    assert result.location_risk in {"High-Risk Region", "Xinjiang"}


def test_clear_case(sample_service):
    result = sample_service.screen_entity(
        "Acme Trading",
        "Toronto, Canada",
    )
    assert result.risk_level in {"Review", "High Risk", "Blocked"}
    assert result.match_found is True


def test_adjacent_region_drives_review(sample_service):
    result = sample_service.screen_entity(
        "Acme Trading",
        "Lanzhou, Gansu, China",
    )
    # Adjacent region -> at least Review, can be escalated to High/Blocked by score
    assert result.location_risk == "Adjacent Region"
    assert result.risk_level in {"Review", "High Risk", "Blocked"}


# ------------------------------
# TOOL-level tests
# (same input shape as origin determination)
# ------------------------------


def test_uflpa_screen_from_bom_basic_block():
    """
    uflpa_screen_from_bom should:
      - Extract suppliers from materials
      - Screen them
      - Return entities + results
    """
    product = {
        "sku": "TSHIRT-100",
        "description": "Men's T-shirt",
        "hs_code": "6109.10",
        "manufacturing_location": "Vietnam",
    }
    materials = [
        {
            "name": "cotton fabric",
            "supplier_name": "Xinjiang Production and Construction Corps",
            "supplier_address": "Urumqi, Xinjiang, China",
            "country_of_origin": "China",
        },
        {
            "name": "sewing thread",
            "supplier_name": "Nice Mills",
            "supplier_address": "Ho Chi Minh City, Vietnam",
        },
    ]
    processes = []  # not used by UFLPA, but passed for signature compatibility

    out = uflpa_screen_from_bom(product, materials, processes)

    # Structure checks
    assert "entities" in out
    assert "results" in out
    assert len(out["entities"]) == 2
    assert len(out["results"]) == 2

    # Find the blocked supplier result
    blocked = [
        r for r in out["results"] if r["entity_name"].startswith("Xinjiang Production")
    ]
    assert (
        blocked
    ), "Expected at least one blocked / high-risk supplier for Xinjiang entity"
    assert blocked[0]["risk_level"] in {"Blocked", "High Risk"}


def test_uflpa_screen_from_bom_deduplicates_suppliers():
    """
    If the same supplier appears in multiple BOM lines, the tool
    should only screen them once.
    """
    product = {
        "sku": "HOODIE-200",
        "description": "Hoodie",
        "hs_code": "6110.30",
        "manufacturing_location": "Vietnam",
    }
    materials = [
        {
            "name": "fleece fabric",
            "supplier_name": "Acme Textiles",
            "supplier_address": "Shenzhen, China",
        },
        {
            "name": "rib fabric",
            "supplier_name": "Acme Textiles",  # same supplier
            "supplier_address": "Shenzhen, China",  # same address
        },
    ]
    processes = []

    out = uflpa_screen_from_bom(product, materials, processes)

    # Should only have one entity + one result
    assert len(out["entities"]) == 1
    assert len(out["results"]) == 1
    assert out["entities"][0]["name"] == "Acme Textiles"


def test_uflpa_screen_from_bom_handles_missing_supplier_fields():
    """
    Materials without supplier info should be ignored gracefully.
    """
    product = {
        "sku": "PANTS-500",
        "description": "Trousers",
        "hs_code": "6203.42",
        "manufacturing_location": "Pakistan",
    }
    materials = [
        {
            "name": "fabric with supplier",
            "supplier_name": "Safe Supplier",
            "supplier_location": "Dhaka, Bangladesh",
        },
        {
            "name": "trim with no supplier",
            # No supplier_name / supplier
        },
    ]
    processes = []

    out = uflpa_screen_from_bom(product, materials, processes)

    # Only the material with supplier_name should be included
    assert len(out["entities"]) == 1
    assert out["entities"][0]["name"] == "Safe Supplier"
