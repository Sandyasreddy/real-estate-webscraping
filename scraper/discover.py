"""
Discover mode — find all projects matching search criteria on Housing.com.

Strategy:
  1. Build a Housing.com search URL from config (city, BHK)
  2. Paginate through search result pages using Chrome TLS impersonation
  3. Collect all /in/buy/projects/page/ URLs
  4. Scrape each project page

Note on price filters:
  Housing.com's price filter params are not stable across regions.
  Set min_price_cr / max_price_cr in config and the results will be
  post-filtered after scraping using the extracted price_range field.
"""

import re
import time
from .fetch import fetch_page, PROJECT_URL_RE, NAV_SUFFIX_RE
from .extract import extract

CITY_SLUGS: dict[str, str] = {
    "noida": "noida",
    "greater noida": "greater-noida",
    "noida extension": "noida-extension",
    "greater noida west": "greater-noida-west",
    "delhi": "delhi",
    "gurgaon": "gurgaon",
    "gurugram": "gurugram",
    "mumbai": "mumbai",
    "bangalore": "bangalore",
    "bengaluru": "bengaluru",
    "pune": "pune",
    "hyderabad": "hyderabad",
    "chennai": "chennai",
    "nagpur": "nagpur",
}


def _city_slug(city: str) -> str:
    return CITY_SLUGS.get(city.lower().strip(), city.lower().replace(" ", "-"))


def _build_search_url(city: str, bhk: list | None, page: int) -> str:
    """
    Construct a Housing.com search URL.

    BHK filter uses Housing.com's path-based format:
      1 BHK  → https://housing.com/in/buy/1-bhk-flats-for-sale-in-noida
      2+3BHK → https://housing.com/in/buy/2-3-bhk-flats-for-sale-in-noida
      all    → https://housing.com/in/buy/flats-for-sale-in-noida
    """
    slug = _city_slug(city)
    if bhk:
        bhk_prefix = "-".join(str(b) for b in sorted(bhk)) + "-bhk-"
    else:
        bhk_prefix = ""
    base = f"https://housing.com/in/buy/{bhk_prefix}flats-for-sale-in-{slug}"
    return f"{base}?page={page}" if page > 1 else base


def _price_cr(price_str: str) -> float | None:
    """Parse a price string like '1.25 Cr' or '85 L' to crores."""
    if not price_str:
        return None
    m = re.search(r'([\d\.]+)\s*(Cr|L)', price_str, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    return val if m.group(2).upper() == "CR" else val / 100


def _within_price(result: dict, min_cr: float | None, max_cr: float | None) -> bool:
    if min_cr is None and max_cr is None:
        return True
    price_range = result.get("price_range") or ""
    parts = re.split(r'\s*[-\u2013]\s*', price_range)
    if len(parts) < 2:
        return True  # can't filter, keep it
    low = _price_cr(parts[0])
    high = _price_cr(parts[1])
    if low is None or high is None:
        return True
    if min_cr is not None and high < min_cr:
        return False
    if max_cr is not None and low > max_cr:
        return False
    return True


def _collect_urls(city: str, bhk: list | None, max_pages: int, between: int) -> list[str]:
    all_urls: set[str] = set()
    for page in range(1, max_pages + 1):
        url = _build_search_url(city, bhk, page)
        print(f"  Search page {page}: {url}")
        html = fetch_page(url)
        if not html:
            print(f"  Fetch failed — stopping pagination")
            break
        raw_urls = PROJECT_URL_RE.findall(html)
        clean_urls = {NAV_SUFFIX_RE.sub("", u) for u in raw_urls}
        new = clean_urls - all_urls
        if not new:
            print(f"  No new project URLs on page {page} — stopping")
            break
        print(f"  +{len(new)} new URLs (total {len(all_urls) + len(new)})")
        all_urls.update(new)
        if page < max_pages:
            time.sleep(between)
    return list(all_urls)


def run(cfg: dict, rate_limit: dict) -> list[dict]:
    city = cfg.get("city", "noida")
    bhk = cfg.get("bhk")
    max_pages = cfg.get("max_pages", 5)
    min_price_cr = cfg.get("min_price_cr")
    max_price_cr = cfg.get("max_price_cr")
    between = rate_limit.get("between_projects", 4)

    print(f"\n=== Discover mode: {city}  BHK={bhk}  pages={max_pages} ===")
    urls = _collect_urls(city, bhk, max_pages, between)
    print(f"\nCollected {len(urls)} project URLs — scraping each...\n")

    results = []
    for i, url in enumerate(urls, 1):
        slug = url.rstrip("/").split("/")[-1][:55]
        print(f"[{i}/{len(urls)}]  {slug}")
        html = fetch_page(url)
        if not html:
            print(f"  Fetch failed")
            time.sleep(5)
            continue

        data = extract(html)
        data["housing_url"] = url

        if not _within_price(data, min_price_cr, max_price_cr):
            print(f"  Skipping — price {data.get('price_range')} outside range")
            time.sleep(between)
            continue

        results.append(data)
        print(f"  buildings={data.get('buildings')}  BHK={data.get('bhk_types')}  "
              f"price={data.get('price_range')}")
        time.sleep(between)

    return results
