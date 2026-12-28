"""
Scrape all 35 Bengaluru projects from realestatechecker.in — a Karnataka
RERA data mirror (not behind Akamai, unlike Housing.com, so plain requests
work with no stealth browser needed).

For each project in config/projects_bengaluru.csv:
  1. GET /search?q=<name> to find its /project/<city>/<slug> page
  2. GET that page, parse the <dl class="facts"> label/value block
  3. Verify the RERA ID matches exactly

This site doesn't carry units/BHK/land-area/price/amenities — it's a
registration-record mirror, not a marketing listing — so it fills in
developer/district/status/possession-adjacent facts, not full project specs.

Usage: python pipeline/run_rera_checker.py
"""

import csv
import json
import os
import re
import sys
import time
import urllib.parse

import requests
from bs4 import BeautifulSoup

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = "https://www.realestatechecker.in"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}
BETWEEN_REQUESTS = 3  # seconds — no Akamai here, but stay polite
# Reference input list — place your projects_bengaluru.csv (columns: name, rera_id) here.
PROJECTS_CSV = "config/projects_bengaluru.csv"
OUT_CSV = "output/rera_checker.csv"
OUT_JSON = "output/rera_checker.json"

PROJECT_LINK_RE = re.compile(r'/project/[a-z0-9-]+/[a-z0-9-]+')


def load_projects(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def get(url: str, params: dict | None = None) -> str | None:
    # Deliberately NOT reusing a requests.Session here: reusing one (shared
    # cookies/connection) was confirmed to make the site silently serve the
    # generic "Search builders & projects" shell instead of running the
    # query on the 2nd+ request in a session, even though it still returns
    # HTTP 200 — a fresh connection per request avoided that reliably.
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=20)
        if resp.status_code == 200:
            return resp.text
        print(f"  HTTP {resp.status_code} for {url}")
    except Exception as e:
        print(f"  fetch error: {e}")
    return None


def find_project_url(name: str) -> str | None:
    html = get(f"{BASE}/search", params={"q": name})
    if not html:
        return None
    links = PROJECT_LINK_RE.findall(html)
    return BASE + links[0] if links else None


def parse_project_page(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    facts = {}
    dl = soup.find("dl", class_="facts")
    if dl:
        dts = dl.find_all("dt")
        dds = dl.find_all("dd")
        for dt, dd in zip(dts, dds):
            facts[dt.get_text(strip=True)] = dd.get_text(strip=True)
    return facts


def scrape_one(name: str, rera_id: str) -> dict:
    url = find_project_url(name)
    if not url:
        return {"input_name": name, "rera_id": rera_id, "found": False,
                "note": "no search result on realestatechecker.in"}
    time.sleep(1)
    html = get(url)
    if not html:
        return {"input_name": name, "rera_id": rera_id, "found": False,
                "listing_url": url, "note": "search matched a page but fetch failed"}

    facts = parse_project_page(html)
    page_rera = facts.get("RERA registration no.", "")
    rera_match = page_rera.strip() == rera_id.strip()

    return {
        "input_name": name,
        "rera_id": rera_id,
        "found": True,
        "listing_url": url,
        "rera_match": rera_match,
        "page_rera_id": page_rera,
        "acknowledgement_no": facts.get("Acknowledgement no."),
        "status_on_register": facts.get("Status on register"),
        "promoter": facts.get("Promoter (as registered)"),
        "district": facts.get("District"),
        "taluk_location": facts.get("Taluk / location"),
        "area": facts.get("Area"),
    }


def main():
    projects = load_projects(PROJECTS_CSV)
    results = []
    for i, p in enumerate(projects, 1):
        name = p["name"].strip()
        rera_id = p.get("rera_id", "").strip()
        print(f"\n[{i}/{len(projects)}] {name}")
        r = scrape_one(name, rera_id)
        status = "MATCH" if r.get("rera_match") else ("found-no-match" if r.get("found") else "not found")
        print(f"  {status}  promoter={r.get('promoter')}  url={r.get('listing_url')}")
        results.append(r)
        if i < len(projects):
            time.sleep(BETWEEN_REQUESTS)

    os.makedirs(os.path.dirname(OUT_JSON) or ".", exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    keys = ["input_name", "rera_id", "found", "rera_match", "page_rera_id", "promoter",
            "status_on_register", "district", "taluk_location", "area",
            "acknowledgement_no", "listing_url", "note"]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        for row in results:
            w.writerow(row)

    matched = sum(1 for r in results if r.get("rera_match"))
    found_no_match = sum(1 for r in results if r.get("found") and not r.get("rera_match"))
    not_found = sum(1 for r in results if not r.get("found"))
    print(f"\n{'=' * 50}")
    print(f"  RERA ID matched : {matched}")
    print(f"  Found, no match : {found_no_match}")
    print(f"  Not found       : {not_found}")
    print(f"{'=' * 50}")
    print(f"Saved -> {OUT_JSON}")
    print(f"Saved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
