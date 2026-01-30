import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from lxml import etree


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


def normalize_text(text: str) -> str:
    """Collapse whitespace and strip trailing punctuation."""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    return cleaned.strip(" ;.")


def parse_aliases(raw: str) -> list[str]:
    """
    Extract aliases from a parenthetical clause.

    Heuristic: drop leading keywords, then split on semicolons or commas.
    """
    cleaned = raw.lower()
    cleaned = re.sub(
        r"\b(also known as|including|aliases?|alias|formerly known as|and subsidiaries)\b[: ]*",
        "",
        cleaned,
    )
    # Split on semicolons first, then commas, then " and "
    parts = re.split(r";", cleaned)
    aliases = []
    for part in parts:
        for sub in re.split(r",|\band\b", part):
            alias = normalize_text(sub)
            if alias and alias.lower() not in CORPORATE_SUFFIXES:
                aliases.append(alias)
    return aliases


def parse_entity_text(text: str) -> tuple[str, list[str]]:
    """
    Split entity text into primary name and aliases (if present in parentheses).
    """
    # Capture first parenthetical group if present.
    m = re.search(r"\(([^)]*)\)", text)
    aliases = []
    base = text
    if m:
        base = text[: m.start()]
        aliases = parse_aliases(m.group(1))
    return normalize_text(base), aliases


def extract_entries(xml_path: Path, as_of: str):
    tree = etree.parse(str(xml_path))
    root = tree.getroot()

    current_section = None
    merged = defaultdict(lambda: {"aliases": set(), "notes": set(), "section": None})

    for elem in root.iter():
        if elem.tag == "HD":
            heading = normalize_text(" ".join(elem.itertext()))
            if heading.startswith("UFLPA Section"):
                current_section = heading
        if elem.tag == "FP":
            text = normalize_text(" ".join(elem.itertext()))
            if not text:
                continue
            name, aliases = parse_entity_text(text)
            entry = merged[name]
            entry["aliases"].update(aliases)
            entry["notes"].add(text)
            entry["section"] = entry["section"] or current_section

    results = []
    for name, data in merged.items():
        results.append(
            {
                "name": name,
                "aliases": sorted(a for a in data["aliases"] if a),
                "notes": sorted(data["notes"]),
                "section": data["section"],
                "last_updated": as_of,
            }
        )
    results.sort(key=lambda r: r["name"].lower())
    return results


def main():
    parser = argparse.ArgumentParser(description="Parse UFLPA XML into JSON list")
    parser.add_argument("--xml", required=True, help="Path to UFLPA XML file")
    parser.add_argument("--out", required=True, help="Path to output JSON")
    parser.add_argument("--date", required=True, help="As-of date (YYYY-MM-DD)")
    args = parser.parse_args()

    xml_path = Path(args.xml)
    out_path = Path(args.out)
    entries = extract_entries(xml_path, args.date)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(entries, indent=2, ensure_ascii=False))
    print(f"Wrote {len(entries)} entities to {out_path}")


if __name__ == "__main__":
    main()
