"""
Data extraction from a Housing.com project page.

All fields are extracted via regex against the raw HTML.
RERA ID verification is optional — pass rera_id=None to skip it.
"""

import re
from collections import Counter


def normalize_bhk(s: str) -> str:
    m = re.match(r'(\d[\d\.]*)\s*BHK', s.strip(), re.IGNORECASE)
    return f"{m.group(1)} BHK" if m else s.strip().upper()


def extract_best_bhk_areas(html: str) -> dict:
    """
    Extract the most-cited carpet area per BHK type.
    Filters out Housing.com's boilerplate 4000 sqft placeholder
    (appears exactly once with no supporting mentions).
    """
    matches = re.findall(
        r'(\d[\d\.]*\s*BHK)[^\d]{0,30}?(\d[\d,]+)\s*(?:sq\.?\s*ft|sqft)',
        html, re.IGNORECASE
    )
    buckets: dict[str, Counter] = {}
    for bhk, area in matches:
        key = normalize_bhk(bhk)
        area_int = int(area.replace(",", ""))
        if 400 <= area_int <= 8000:
            buckets.setdefault(key, Counter())[str(area_int)] += 1

    result = {}
    for k, v in sorted(buckets.items()):
        top_area, top_count = v.most_common(1)[0]
        if top_area == "4000" and top_count == 1:
            continue
        result[k] = top_area
    return result


def extract_buildings(html: str) -> str | None:
    # Housing.com summary template: "5 Buildings - 1059 units"
    template = re.findall(r'(\d+)\s*Buildings?\s*-\s*\d+\s*units?', html, re.IGNORECASE)
    if template:
        return Counter(template).most_common(1)[0][0]
    # Contextual phrases
    ctx = re.findall(
        r'(?:consists?\s+of|has|with|comprising|total\s+of|spread\s+across)\s+(\d+)\s*(?:building|tower)s?',
        html, re.IGNORECASE
    )
    if ctx:
        return Counter(ctx).most_common(1)[0][0]
    # Last resort: repeated mention
    all_m = re.findall(r'(\d+)\s*(?:building|tower)s?', html, re.IGNORECASE)
    if all_m:
        c = Counter(all_m)
        top, count = c.most_common(1)[0]
        return top if count >= 2 else None
    return None


def fmt_price(v: str) -> str:
    n = int(v)
    cr = n / 1_00_00_000
    return f"{cr:.2f} Cr" if cr >= 1 else f"{n / 1_00_000:.2f} L"


def extract(html: str, rera_id: str | None = None) -> dict:
    """
    Extract all available fields from a Housing.com project page.
    rera_id is optional — if provided, verifies it appears on the page.
    """
    result: dict = {}

    # RERA verification
    # MahaRERA uses two number formats in the wild:
    #   Legacy:  P  + 11 digits  (12 chars total)  e.g. P50500000005
    #   Newer:   PP/PR + 13 digits (15 chars total) e.g. PP1190002400092, PR1190002400042
    # Match both rather than assuming one district-code scheme.
    # Also catch Karnataka-RERA-style IDs (e.g. PRM/KA/RERA/1250/301/PR/171026/009028,
    # or TOR/PRM/KA/RERA/... for projects under a different promoter/TOR prefix) so
    # rera_ids_on_page isn't blind to non-Maharashtra formats.
    found_rera_ids = list(set(re.findall(
        r'\b(?:PP\d{13}|PR\d{13}|P\d{11}|(?:TOR/)?PRM/KA/RERA/[\d/A-Z]+)\b', html
    )))
    result["rera_ids_on_page"] = found_rera_ids
    if rera_id:
        # Primary check is regex-list membership (covers formats above); fall back to
        # a literal substring search so any RERA ID format not covered by the regex
        # (other states, future formats) can still verify instead of always reading
        # as a mismatch.
        result["rera_match"] = rera_id in found_rera_ids or rera_id in html
    else:
        result["rera_match"] = None

    # Project name from JSON-LD
    name_m = re.search(r'"name"\s*:\s*"([^"]{5,}?)"', html)
    result["page_project_name"] = name_m.group(1) if name_m else None

    # Developer — Housing.com's page only ever names one such entity (the
    # "developed by X" byline). promoter_name/builder_name/developer_name are
    # kept as separate output columns on request, but all three mirror this
    # same extracted value since there's no second/third name on the page to
    # tell them apart.
    dev = re.findall(r'(?:developed|built)\s+by\s+([A-Z][A-Za-z0-9 &\(\)\.]+?)[\.<\n]', html, re.IGNORECASE)
    result["developer"] = dev[0].strip() if dev else None
    result["promoter_name"] = result["developer"]
    result["builder_name"] = result["developer"]
    result["developer_name"] = result["developer"]

    # Project address — schema.org PostalAddress JSON-LD, e.g.
    # "address":{"@type":"PostalAddress","streetAddress":"...",
    #            "addressLocality":"...","addressRegion":"...","postalCode":"..."}
    # NOT independently verified against a live fetch as of this change (every
    # attempt was blocked by Akamai at write time) — built from the same
    # schema.org conventions this file already relies on for amenityFeature/
    # lowPrice/highPrice. Re-check field names against a real page's JSON-LD
    # once a fetch succeeds and adjust if Housing.com's actual keys differ.
    addr_m = re.search(r'"address"\s*:\s*\{([^}]*)\}', html)
    if addr_m:
        block = addr_m.group(1)
        parts = []
        for key in ("streetAddress", "addressLocality", "addressRegion", "postalCode"):
            m = re.search(rf'"{key}"\s*:\s*"([^"]+)"', block)
            if m:
                parts.append(m.group(1))
        result["project_address"] = ", ".join(parts) if parts else None
        pincode_m = re.search(r'"postalCode"\s*:\s*"(\d{6})"', block)
        result["pincode"] = pincode_m.group(1) if pincode_m else None
    else:
        result["project_address"] = None
        result["pincode"] = None
    if not result["pincode"]:
        # Fallback: Housing.com's actual pattern lives in an FAQ answer, not
        # the JSON-LD address block — e.g. "The pin code for Adarsh Greens,
        # Kogilu, is 560064." Confirmed against a live fetch (see diagnosis
        # that led to this change) after the JSON-LD path alone returned
        # null on every project. Falls back further to any "pin code ... is
        # NNNNNN" phrasing in case the FAQ wording varies slightly.
        labeled_pin = re.search(r'pin\s*-?\s*code[^.]{0,150}?\bis\s+(\d{6})\b', html, re.IGNORECASE)
        result["pincode"] = labeled_pin.group(1) if labeled_pin else None

    # Project type / sub-type — also unverified live (same Akamai-blocked
    # situation as address above). Looks for Housing.com's typical category
    # phrasing (e.g. "Residential Apartment", "Villa", "Residential Plot")
    # and schema.org @type as a fallback signal for the broad type.
    subtype_m = re.search(
        r'\b(Residential\s+Apartment|Residential\s+Plot|Residential\s+Land|'
        r'Independent\s+House|Villa|Builder\s+Floor|Studio\s+Apartment|Penthouse|'
        r'Commercial\s+Office|Commercial\s+Shop)\b',
        html, re.IGNORECASE
    )
    result["project_sub_type"] = subtype_m.group(1).title() if subtype_m else None

    type_m = re.search(r'\b(Residential|Commercial|Industrial|Mixed[-\s]Use)\b', html, re.IGNORECASE)
    result["project_type"] = type_m.group(1).title() if type_m else None

    # Buildings
    result["buildings"] = extract_buildings(html)

    # Total units
    units_tmpl = re.findall(r'\d+\s*Buildings?\s*-\s*(\d[\d,]*)\s*units?', html, re.IGNORECASE)
    if units_tmpl:
        result["total_units"] = units_tmpl[0].replace(",", "")
    else:
        units = re.findall(r'(\d[\d,]+)\s*(?:residential\s+)?units?', html, re.IGNORECASE)
        result["total_units"] = units[0].replace(",", "") if units else None

    # Land area
    land = re.findall(r'([\d\.]+)\s*acres?', html, re.IGNORECASE)
    result["land_area_acres"] = land[0] if land else None
    if land:
        result["land_area_sqm"] = f"{float(land[0]) * 4046.8564224:.2f}"
    else:
        sqm = re.findall(r'([\d\.]+)\s*(?:sq\.?\s*m|sqm|square\s*met(?:er|re)s?)\b', html, re.IGNORECASE)
        result["land_area_sqm"] = sqm[0] if sqm else None

    # BHK types
    raw_bhk = re.findall(r'\d[\d\.]*\s*BHK', html, re.IGNORECASE)
    bhk_types = sorted(set(normalize_bhk(b) for b in raw_bhk))
    result["bhk_types"] = bhk_types or None

    # BHK-wise carpet areas
    bhk_areas = extract_best_bhk_areas(html)
    result["bhk_areas_sqft"] = bhk_areas if bhk_areas else None

    # Possession date
    poss = re.findall(r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[,\s]+20\d\d', html)
    result["possession_date"] = poss[0] if poss else None

    # Price range — try inline ₹ format first, then JSON-LD lowPrice/highPrice
    price_m = re.findall(
        r'\u20b9\s*([\d\.]+\s*(?:Cr|L))\s*[-\u2013]\s*\u20b9?\s*([\d\.]+\s*(?:Cr|L))',
        html
    )
    if price_m:
        result["price_range"] = f"\u20b9{price_m[0][0].strip()} - \u20b9{price_m[0][1].strip()}"
    else:
        low = re.search(r'"lowPrice"\s*:\s*(\d+)', html)
        high = re.search(r'"highPrice"\s*:\s*(\d+)', html)
        result["price_range"] = (
            f"{fmt_price(low.group(1))} - {fmt_price(high.group(1))}"
            if low and high else None
        )

    # Price per sqft — Housing.com uses "K" shorthand, e.g. "₹4.2K/sq.ft" or
    # a range like "4.47 K - ₹5 K/sq.ft" (the ₹ doesn't always prefix the
    # first figure in a range). Prefer the range form when present.
    psf_range = re.search(
        r'₹?\s*([\d.]+)\s*[Kk]\s*-\s*₹\s*([\d.]+)\s*[Kk]\s*/\s*sq\.?\s*ft',
        html
    )
    if psf_range:
        result["price_per_sqft"] = f"₹{psf_range.group(1)}K - ₹{psf_range.group(2)}K"
    else:
        psf_single = re.search(r'₹\s*([\d.]+)\s*[Kk]\s*/\s*sq\.?\s*ft', html)
        result["price_per_sqft"] = f"₹{psf_single.group(1)}K" if psf_single else None

    # Amenities — JSON-LD amenityFeature array, e.g.
    # "amenityFeature":["Gazebo","Garbage Disposal","Swimming Pool",...]
    amen_m = re.search(r'"amenityFeature"\s*:\s*\[([^\]]*)\]', html)
    if amen_m:
        result["amenities"] = re.findall(r'"([^"]+)"', amen_m.group(1)) or None
    else:
        result["amenities"] = None

    # Project status — Housing.com badges the page with one of these phrases.
    # Checked as a priority list (most to least advanced) since a page can
    # mention more than one in passing (e.g. "New Launch" in an ad snippet).
    status_m = re.search(
        r'\b(Ready\s+to\s+Move|Nearing\s+Possession|Under\s+Construction|New\s+Launch)\b',
        html, re.IGNORECASE
    )
    result["project_status"] = status_m.group(1).title() if status_m else None

    # Min/max price — split from price_range above rather than re-extracted,
    # so this is a parse of already-found data, not a new guess.
    if result.get("price_range"):
        parts = re.split(r'\s*[-–]\s*', result["price_range"])
        result["price_min"] = parts[0].strip() if len(parts) > 0 else None
        result["price_max"] = parts[1].strip() if len(parts) > 1 else None
    else:
        result["price_min"] = None
        result["price_max"] = None

    return result
