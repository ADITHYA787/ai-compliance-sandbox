import json
from pathlib import Path
import sys
from mcp.server.fastmcp import FastMCP
import logging
from services.hts_service import HTSService
import pymupdf

hts_service = HTSService()

hts_classification_mcp = FastMCP(name="HTS-Classification-Server", 
              instructions="""
              This server provides Harmonized Tariff Schedule (HTS) classification and duty calculation services. It can: 
              (1) identify appropriate HTS codes for product descriptions, 
              (2) retrieve general and special duty rates mapped to HTS codes, and 
              (3) calculate import duties based on HTS classification and applicable rates.
              """)

logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
                    stream=sys.stderr)
logger = logging.getLogger(__name__)

GRI_DIR = Path(__file__).parent.parent / "resources" / "gri"


@hts_classification_mcp.tool()
async def search_hts_code(product_description: str) -> dict:
    return hts_service.search_hts_code(product_description)


@hts_classification_mcp.tool()
def calculate_duty(
    ad_valorem_rate: float = 0.0,
    per_unit_rate: float = 0.0,
    customs_value: float = 0.0,
    quantity: float = 0.0,
    unit: str = "kg"
) -> dict:
    """Calculate import duty from parsed rate components.

    Args:
        ad_valorem_rate: Percentage rate as decimal (e.g., 5.3 for 5.3%)
        per_unit_rate: Rate per unit in dollars (e.g., 0.02 for 2¢/kg)
        customs_value: CIF value in USD
        quantity: Quantity of goods
        unit: Unit of measure (kg, No., doz, etc.)
    """
    ad_valorem_duty = customs_value * (ad_valorem_rate / 100)
    per_unit_duty = quantity * per_unit_rate
    total_duty = round(ad_valorem_duty + per_unit_duty, 2)

    return {
        "ad_valorem_duty": round(ad_valorem_duty, 2),
        "per_unit_duty": round(per_unit_duty, 2),
        "total_duty": total_duty,
        "customs_value": customs_value,
        "quantity": quantity,
        "unit": unit
    }


# Official titles for GRI and General Notes
GRI_INDEX = {
    "1": {
        "title": "General Note 1 - Tariff Treatment of Imported Goods and of Vessel Equipments, Parts and Repairs",
        "description": "Defines tariff treatment categories for imported goods"
    },
    "2": {
        "title": "General Note 2 - Customs Territory of the United States",
        "description": "Defines the customs territory of the United States"
    },
    "3": {
        "title": "General Note 3 - Rates of Duty",
        "description": "Explains the three columns of duty rates (General, Special, Column 2)"
    },
    "4": {
        "title": "General Note 4 - Generalized System of Preferences (GSP)",
        "description": "Duty-free treatment for eligible developing countries (Program A/A+)"
    },
    "5": {
        "title": "General Note 5 - Automotive Products Trade Act",
        "description": "Special tariff provisions for automotive products"
    },
    "6": {
        "title": "General Note 6 - Agreement on Trade in Civil Aircraft",
        "description": "Duty elimination for civil aircraft and parts"
    },
    "7": {
        "title": "General Note 7 - Caribbean Basin Economic Recovery Act (CBERA)",
        "description": "Duty-free treatment for Caribbean Basin countries (Program E)"
    },
    "8": {
        "title": "General Note 8 - United States-Israel Free Trade Area Implementation Act of 1985",
        "description": "FTA with Israel (Program IL)"
    },
    "9": {
        "title": "General Note 9 - United States-Canada Free-Trade Agreement (Suspended)",
        "description": "Suspended - replaced by USMCA"
    },
    "10": {
        "title": "General Note 10 - Products of the Freely Associated States",
        "description": "Special treatment for Freely Associated States"
    },
    "11": {
        "title": "General Note 11 - United States-Mexico-Canada Agreement (USMCA)",
        "description": "FTA with Mexico and Canada (Program S+/MX/CA)"
    },
    "12": {
        "title": "General Note 12 - North American Free Trade Agreement (Deleted)",
        "description": "Deleted - replaced by USMCA (General Note 11)"
    },
    "13": {
        "title": "General Note 13 - Pharmaceutical Products and Related Appendix",
        "description": "Special duty treatment for pharmaceutical products"
    },
    "14": {
        "title": "General Note 14 - Intermediate Chemicals for Dyes and Related Appendix",
        "description": "Special duty treatment for intermediate chemicals"
    },
    "15": {
        "title": "General Note 15 - Exclusions from Tariff Rate Quotas",
        "description": "Rules for tariff rate quota exclusions"
    },
    "16": {
        "title": "General Note 16 - African Growth and Opportunity Act (AGOA)",
        "description": "Duty-free treatment for eligible African countries (Program D)"
    },
    "17": {
        "title": "General Note 17 - United States-Caribbean Basin Trade Partnership Act of 2000 (CBPTA)",
        "description": "Enhanced preferences for Caribbean Basin countries"
    },
    "18": {
        "title": "General Note 18 - United States-Jordan Free Trade Area Implementation Act",
        "description": "FTA with Jordan (Program JO)"
    },
    "25": {
        "title": "General Note 25 - United States-Singapore Free Trade Agreement",
        "description": "FTA with Singapore (Program SG)"
    },
    "26": {
        "title": "General Note 26 - United States-Chile Free Trade Agreement",
        "description": "FTA with Chile (Program CL)"
    },
    "27": {
        "title": "General Note 27 - United States-Morocco Free Trade Agreement",
        "description": "FTA with Morocco (Program MA)"
    },
    "28": {
        "title": "General Note 28 - United States-Australia Free Trade Agreement",
        "description": "FTA with Australia (Program AU)"
    },
    "29": {
        "title": "General Note 29 - Dominican Republic-Central America-United States Free Trade Agreement (DR-CAFTA)",
        "description": "FTA with DR-CAFTA countries (Program P/P+)"
    },
    "30": {
        "title": "General Note 30 - United States-Bahrain Free Trade Agreement",
        "description": "FTA with Bahrain (Program BH)"
    },
    "31": {
        "title": "General Note 31 - United States-Oman Free Trade Agreement",
        "description": "FTA with Oman (Program OM)"
    },
    "32": {
        "title": "General Note 32 - United States-Peru Trade Promotion Agreement",
        "description": "FTA with Peru (Program PE)"
    },
    "33": {
        "title": "General Note 33 - United States-Korea Free Trade Agreement",
        "description": "FTA with South Korea (Program KR)"
    },
    "34": {
        "title": "General Note 34 - United States-Colombia Trade Promotion Agreement",
        "description": "FTA with Colombia (Program CO)"
    },
    "35": {
        "title": "General Note 35 - United States-Panama Trade Promotion Agreement",
        "description": "FTA with Panama (Program PA)"
    },
    "36": {
        "title": "General Note 36 - Trade Agreement between the United States and Japan",
        "description": "Trade agreement with Japan (Program JP)"
    }
}


def convert_pdfs_to_text(pdf_dir:str):
    """Convert all PDFs in a directory to text files."""
    pdf_path = Path(pdf_dir)
    for pdf_file in sorted(pdf_path.glob("*.pdf")):
        text_file = pdf_file.with_suffix(".txt")
        if text_file.exists():
            continue  # Skip if text file already exists
        try:
            doc = pymupdf.open(pdf_file)
            text = ""
            for page in doc:
                text += page.get_text()
            doc.close()
            with open(text_file, "w", encoding="utf-8") as f:
                f.write(text)
            logger.info(f"Converted {pdf_file} to {text_file}")
        except Exception as e:
            logger.error(f"Error converting {pdf_file}: {e}")

@hts_classification_mcp.resource("gri://index")
def get_gri_index() -> str:
    index = []

    for key, info in GRI_INDEX.items():
        index.append({
            "gri_number": key,
            "title": info["title"],
            "description": info["description"]
        })
    return json.dumps(index, indent=2)

@hts_classification_mcp.tool()
def get_gri_rule(rule_number: str) -> str:
    """Get full text of a General Note by number."""
    title = GRI_INDEX.get(rule_number, {}).get("title", f"General Note {rule_number}")
    text_file = GRI_DIR / f"General Note {rule_number}.txt"
    
    if not text_file.exists():
        return f"{title} - file not found"
    
    try:
        with open(text_file, "r", encoding="utf-8") as f:
            content = f.read()
        return f"{title}\n\n{content}"
    except Exception as e:
        logger.error(f"Error reading {text_file}: {e}")
        return f"{title} - error reading file"

def main():
    hts_classification_mcp.run(transport="stdio")

if __name__ == "__main__":
    logger.info("Starting HTS Classification MCP Server...")
    main()

