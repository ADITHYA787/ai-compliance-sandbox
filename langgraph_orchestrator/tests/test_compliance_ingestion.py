from orchestrator.nodes import build_compliance_payload


def test_build_compliance_payload_exact_schema():
    state = {
        "extracted_json": {
            "product_name": "T-shirt",
            "product_description": "cotton tee",
            "line_items": [
                {
                    "description": "cotton fabric",
                    "qty": 10,
                    "unit_price": 2.5,
                    "supplier_name": "ABC Textiles",
                    "supplier_address": "123 Road, City",
                    "country_of_origin": "VN",
                }
            ],
            "declared_origin": "VN",
        },
        "shipment_meta": {"declared_origin": "VN"},
        "hts_final": {"code": "6109.10.00", "confidence": 0.78},
        "retries": {},
        "tool_calls": [],
        "errors": [],
    }

    out = build_compliance_payload(state)
    payload = out["compliance_payload"]

    assert set(payload.keys()) == {"product", "materials", "processes"}
    assert isinstance(payload["product"], dict)
    assert isinstance(payload["materials"], list)
    assert isinstance(payload["processes"], list)

    assert payload["product"]["hs_code"] == "6109.10.00"
    assert payload["product"]["declared_origin"] == "VN"
    assert len(payload["materials"]) == 1
    assert payload["materials"][0]["supplier_name"] == "ABC Textiles"
    assert payload["materials"][0]["country_of_origin"] == "VN"