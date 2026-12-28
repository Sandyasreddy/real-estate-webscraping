"""
Scrape a fixed list of Housing.com project URLs directly — no DDG search,
no RERA ID input required. For when you already have the project page link
(e.g. pasted by hand) and just want the data + brochure pulled off it.

Usage:
  1. Fill in URLS below (or pass a text file, one URL per line, as argv[1]).
  2. python pipeline/run_scrape_urls.py
     python pipeline/run_scrape_urls.py my_urls.txt

Reuses the project's existing Camoufox fetcher (scraper/fetch.py — EXTRACT
stage) and regex extractor (scraper/extract.py — TRANSFORM stage) — same code
run_scrape.py uses, just skipping the DDG-search step since the URL is
already known.
"""

import csv
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Force UTF-8 stdout (prevents crashes on Windows when printing non-ASCII chars)
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from scraper.fetch import fetch_page_scrolled, BROCHURE_RE, close_camoufox_browser
from scraper.extract import extract

# Paste Housing.com project URLs here, or pass a file (one URL per line) as argv[1].
URLS = [
    # "https://housing.com/in/buy/projects/page/...-...",
]

BETWEEN_REQUESTS = 45  # seconds — matches config.yml's documented safe rate;
                        # 15s was tried and got Akamai-blocked (406) on request 2
RETRY_COOLDOWN = 300    # seconds to wait before retrying any "fetch failed" URLs once
OUT_CSV = "output/scraped_urls.csv"
OUT_JSON = "output/scraped_urls.json"


def load_urls() -> list[str]:
    if len(sys.argv) > 1:
        with open(sys.argv[1], encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip() and not line.startswith("#")]
    return [u for u in URLS if u.strip()]


def _scrape_one(url: str) -> dict:
    html = fetch_page_scrolled(url)
    if not html:
        print("  fetch failed")
        return {"input_url": url, "error": "fetch failed"}

    data = extract(html, rera_id=None)  # no expected RERA ID — just report what's on the page
    data["input_url"] = url
    m = BROCHURE_RE.search(html)
    data["brochure_url"] = m.group(0) if m else None

    print(f"  name={data.get('page_project_name')}  "
          f"rera_ids={data.get('rera_ids_on_page')}  "
          f"units={data.get('total_units')}  brochure={'yes' if data['brochure_url'] else 'no'}")
    return data


def scrape(urls: list[str]) -> list[dict]:
    results = []
    for i, url in enumerate(urls, 1):
        print(f"\n[{i}/{len(urls)}] {url}")
        results.append(_scrape_one(url))
        if i < len(urls):
            time.sleep(BETWEEN_REQUESTS)

    # Retry pass — an Akamai 406 right after a successful fetch is common
    # (it reasserts its block for a while), so one blocked request shouldn't
    # permanently drop that URL. Retry once, after a longer cooldown.
    failed_idx = [i for i, r in enumerate(results) if r.get("error") == "fetch failed"]
    if failed_idx:
        print(f"\n=== {len(failed_idx)} fetch(es) failed — retrying after "
              f"{RETRY_COOLDOWN}s cooldown ===")
        time.sleep(RETRY_COOLDOWN)
        for n, idx in enumerate(failed_idx, 1):
            url = results[idx]["input_url"]
            print(f"\n[retry {n}/{len(failed_idx)}] {url}")
            results[idx] = _scrape_one(url)
            if n < len(failed_idx):
                time.sleep(BETWEEN_REQUESTS)

    return results


def save_csv(data: list[dict], path: str):
    if not data:
        return
    keys, seen = [], set()
    for row in data:
        for k in row:
            if k not in seen:
                seen.add(k)
                keys.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for row in data:
            flat = {}
            for k, v in row.items():
                if isinstance(v, (list, dict)):
                    flat[k] = json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else ", ".join(str(x) for x in v)
                else:
                    flat[k] = v
            w.writerow(flat)


def main():
    urls = load_urls()
    if not urls:
        print("No URLs given. Edit URLS in this file, or pass a text file "
              "(one URL per line) as an argument:\n"
              "  python pipeline/run_scrape_urls.py my_urls.txt")
        sys.exit(1)

    try:
        results = scrape(urls)
    finally:
        close_camoufox_browser()

    os.makedirs(os.path.dirname(OUT_JSON) or ".", exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    save_csv(results, OUT_CSV)
    print(f"\nSaved → {OUT_JSON}")
    print(f"Saved → {OUT_CSV}")


if __name__ == "__main__":
    main()
