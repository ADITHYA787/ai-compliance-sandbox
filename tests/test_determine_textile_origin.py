# import pytest

from compliance.origin_determination import determine_textile_origin


def test_wholly_obtained_all_materials_same_country():
    product = {
        "sku": "TSHIRT-100",
        "description": "Men's 100% cotton T-shirt",
        "hs_code": "6109.10",
        "category": "tshirt",
        "manufacturing_location": "Bangladesh",
    }
    materials = [
        {
            "name": "cotton jersey fabric",
            "country_of_origin": "Bangladesh",
            "value": 2.5,
        },
        {"name": "sewing thread", "country": "bangladesh", "value": 0.1},  # lower-case
    ]
    processes = [
        {"step_type": "knit_fabric", "country": "Bangladesh", "value_added": 1.0},
        {"step_type": "cut_and_sew", "country": "Bangladesh", "value_added": 1.5},
    ]

    result = determine_textile_origin(product, materials, processes)

    assert result["origin_country"] == "Bangladesh"
    assert result["method"] == "wholly_obtained"
    assert "wholly obtained" in result["reasoning"].lower()
    assert "step_1_wholly_obtained" in result["debug"]
    assert result["debug"]["step_1_wholly_obtained"]["reason"].startswith(
        "All materials share same origin"
    )


def test_wholly_obtained_no_materials_treated_as_wholly():
    product = {
        "sku": "SCARF-001",
        "description": "Simple scarf",
        "hs_code": "6117.10",
        "category": "scarf",
        "manufacturing_location": "India",
    }
    materials = []
    processes = []

    result = determine_textile_origin(product, materials, processes)

    assert result["origin_country"] == "India"
    assert result["method"] == "wholly_obtained"
    assert "no materials were provided" in result["reasoning"].lower()
    assert result["debug"]["step_1_wholly_obtained"]["reason"].startswith(
        "No materials provided"
    )


def test_not_wholly_obtained_uses_cut_and_sew_country():
    product = {
        "sku": "HOODIE-200",
        "description": "Unisex fleece hoodie",
        "hs_code": "6110.30",
        "category": "hoodie",
        "manufacturing_location": "Vietnam",
    }
    materials = [
        {"name": "fleece fabric", "country_of_origin": "China", "value": 6.0},
        {"name": "zipper", "country_of_origin": "Japan", "value": 0.5},
        {"name": "drawcord", "country": "Vietnam", "value": 0.1},
    ]
    processes = [
        {"step_type": "knit_fabric", "country": "China", "value_added": 2.0},
        {"step_type": "dye_finish", "country": "China", "value_added": 0.5},
        {"step_type": "cut_and_sew", "country": "Vietnam", "value_added": 3.0},
    ]

    result = determine_textile_origin(product, materials, processes)

    assert result["origin_country"] == "Vietnam"
    assert result["method"] == "textile_processing_primary_country"
    assert "dominant textile processing" in result["reasoning"].lower()
    step2 = result["debug"]["step_2_textile_primary_country"]
    assert "cut_sew_value_by_country" in step2
    # Vietnam should have the maximum value among cut_and_sew steps
    assert "vietnam" in step2["cut_sew_value_by_country"]


def test_not_wholly_obtained_no_cut_and_sew_uses_highest_value_country():
    product = {
        "sku": "FABRIC-ROLL",
        "description": "Woven cotton fabric",
        "hs_code": "5208.59",
        "category": "fabric",
        "manufacturing_location": "Turkey",
    }
    materials = [
        {"name": "cotton fiber", "country_of_origin": "Greece", "value": 1.0},
        {"name": "dyestuff", "country": "Germany", "value": 0.3},
    ]
    processes = [
        {"step_type": "spin_yarn", "country": "Greece", "value_added": 0.8},
        {"step_type": "weave_fabric", "country": "Turkey", "value_added": 1.5},
        {"step_type": "dye_finish", "country": "Turkey", "value_added": 0.7},
    ]

    result = determine_textile_origin(product, materials, processes)

    assert result["method"] == "textile_processing_primary_country"
    # Turkey has 1.5 + 0.7 = 2.2 vs Greece 0.8 → Turkey should be picked
    assert result["origin_country"] == "Turkey"
    step2 = result["debug"]["step_2_textile_primary_country"]
    totals = step2["value_by_country_all_steps"]
    assert totals["turkey"] > totals["greece"]


def test_not_wholly_obtained_no_processes_fallback_manufacturing_country():
    product = {
        "sku": "PANTS-500",
        "description": "Cotton trousers",
        "hs_code": "6203.42",
        "category": "pants",
        "manufacturing_location": "Pakistan",
    }
    materials = [
        {"name": "cotton fabric", "country_of_origin": "India", "value": 4.0},
    ]
    processes = []  # no processes

    result = determine_textile_origin(product, materials, processes)

    assert result["origin_country"] == "Pakistan"
    assert result["method"] == "fallback_manufacturing_country"
    assert "falling back to the manufacturing location" in result["reasoning"].lower()
    assert (
        result["debug"]["fallback_manufacturing_country"]["manufacturing_country_raw"]
        == "Pakistan"
    )


def test_undetermined_when_no_mfg_country_and_no_process_data():
    product = {
        "sku": "MYSTERY-001",
        "description": "Unknown origin textile",
        "hs_code": "9999.99",
        "category": "unknown",
        # no manufacturing_location, no country_of_origin, no country
    }
    materials = [
        {"name": "random fabric", "country_of_origin": "Nowhere", "value": 1.0},
    ]
    processes = []  # no process info

    result = determine_textile_origin(product, materials, processes)

    assert result["origin_country"] is None
    assert result["method"] == "undetermined"
    assert "could not determine origin" in result["reasoning"].lower()


def test_country_normalization_case_insensitive_and_trim():
    product = {
        "sku": "TEE-123",
        "description": "Test tee",
        "hs_code": "6109.10",
        "category": "tshirt",
        "manufacturing_location": "  INDIA  ",  # spaces and uppercase
    }
    materials = [
        {
            "name": "jersey fabric",
            "country_of_origin": "india",
            "value": 2.0,
        },  # lowercase
        {"name": "thread", "country": "  India ", "value": 0.1},  # spaces/mixed
    ]
    processes = []

    result = determine_textile_origin(product, materials, processes)

    assert result["origin_country"] == "  INDIA  "
    assert result["method"] == "wholly_obtained"
    # Check that normalization was applied in debug
    step1 = result["debug"]["step_1_wholly_obtained"]
    assert step1["manufacturing_country_normalized"] == "india"
    assert all(
        orig["origin_normalized"] == "india" for orig in step1["all_material_origins"]
    )


def test_material_with_missing_origin_does_not_break_wholly_obtained():
    product = {
        "sku": "TEE-999",
        "description": "Tee with missing material origin",
        "hs_code": "6109.10",
        "category": "tshirt",
        "manufacturing_location": "Bangladesh",
    }
    materials = [
        {"name": "cotton fabric", "country_of_origin": "Bangladesh", "value": 2.0},
        {"name": "thread", "value": 0.1},  # no country fields
    ]
    processes = []

    result = determine_textile_origin(product, materials, processes)

    # The second material's origin_normalized will be empty string -> not a mismatch
    assert result["origin_country"] == "Bangladesh"
    assert result["method"] == "wholly_obtained"
