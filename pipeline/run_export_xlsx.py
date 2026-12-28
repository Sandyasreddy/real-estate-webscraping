"""
Merge scraped output/progress.json data back into a copy of projects.xlsx.

Fills ONLY originally-empty cells for units, config, price, price_per_sqft,
and amenities — never overwrites existing values, and never touches
rera_number/project_name/project_type/asset_type/facing/zone. Row order,
other columns, and the _allowed sheet are preserved exactly.

Also appends two new columns not present in the original sheet: housing_url
(the matched Housing.com project page) and brochure_url (the S3 brochure
PDF link, if found).

Safe to re-run any time (e.g. while the scraper is still running) — writes
to output/projects_filled.xlsx, never to the original projects.xlsx.

LOAD stage: takes the scraper's progress.json (extract+transform output) and
merges it back into a spreadsheet copy.

Usage: python pipeline/run_export_xlsx.py

Place the reference source workbook at config/projects.xlsx before running.
"""

import json
import os
import re
import shutil

import openpyxl

SOURCE = "config/projects.xlsx"
OUTPUT = "output/projects_filled.xlsx"
PROGRESS = "output/progress.json"


def norm_name(name: str) -> str:
    return re.sub(r'\s+', ' ', (name or "").strip().lower())


def bhk_sort_key(bhk: str) -> float:
    m = re.match(r'([\d.]+)', bhk)
    return float(m.group(1)) if m else 0.0


def completeness(r: dict) -> int:
    fields = ("total_units", "bhk_types", "price_range", "price_per_sqft", "amenities")
    return sum(1 for f in fields if r.get(f))


def build_lookup(records: list) -> tuple[dict, dict]:
    by_rera: dict = {}
    by_name: dict = {}
    for r in records:
        rera = r.get("rera_id")
        if rera and (rera not in by_rera or completeness(r) > completeness(by_rera[rera])):
            by_rera[rera] = r
        key = norm_name(r.get("input_name"))
        if key and (key not in by_name or completeness(r) > completeness(by_name[key])):
            by_name[key] = r
    return by_rera, by_name


def main():
    with open(PROGRESS, encoding="utf-8") as f:
        records = json.load(f)
    by_rera, by_name = build_lookup(records)

    shutil.copyfile(SOURCE, OUTPUT)
    wb = openpyxl.load_workbook(OUTPUT)
    ws = wb["projects"]

    header = [c.value for c in ws[1]]
    col = {name: i for i, name in enumerate(header)}

    # New columns not in the original sheet — append at the end.
    for new_col in ("housing_url", "brochure_url"):
        col[new_col] = len(header)
        ws.cell(row=1, column=col[new_col] + 1, value=new_col)
        header.append(new_col)

    filled = {"units": 0, "config": 0, "price": 0, "price_per_sqft": 0,
              "amenities": 0, "housing_url": 0, "brochure_url": 0}
    matched = 0

    for row in ws.iter_rows(min_row=2):
        rera = row[col["rera_number"]].value
        name = row[col["project_name"]].value
        rec = by_rera.get(rera) or by_name.get(norm_name(name))
        if not rec:
            continue
        matched += 1

        units_cell = row[col["units"]]
        if units_cell.value in (None, "") and rec.get("total_units"):
            try:
                units_cell.value = int(rec["total_units"])
                filled["units"] += 1
            except ValueError:
                pass

        config_cell = row[col["config"]]
        if config_cell.value in (None, "") and rec.get("bhk_types"):
            config_cell.value = ", ".join(sorted(rec["bhk_types"], key=bhk_sort_key))
            filled["config"] += 1

        price_cell = row[col["price"]]
        if price_cell.value in (None, "") and rec.get("price_range"):
            price_cell.value = rec["price_range"]
            filled["price"] += 1

        psf_cell = row[col["price_per_sqft"]]
        if psf_cell.value in (None, "") and rec.get("price_per_sqft"):
            psf_cell.value = rec["price_per_sqft"]
            filled["price_per_sqft"] += 1

        amen_cell = row[col["amenities"]]
        if amen_cell.value in (None, "") and rec.get("amenities"):
            amen_cell.value = ", ".join(rec["amenities"])
            filled["amenities"] += 1

        url_cell = row[col["housing_url"]]
        if url_cell.value in (None, "") and rec.get("housing_url"):
            url_cell.value = rec["housing_url"]
            filled["housing_url"] += 1

        brochure_cell = row[col["brochure_url"]]
        if brochure_cell.value in (None, "") and rec.get("brochure_url"):
            brochure_cell.value = rec["brochure_url"]
            filled["brochure_url"] += 1

    wb.save(OUTPUT)
    print(f"Saved -> {OUTPUT}")
    print(f"Matched {matched} of {ws.max_row - 1} master rows to a scraped record")
    print("Cells filled:", filled)


if __name__ == "__main__":
    main()
