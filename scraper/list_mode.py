"""
List mode — scrape a known list of projects from config.yml.

Flow per project:
  1. DDG search by project name → Housing.com URL
  2. Fetch page with Chrome TLS impersonation
  3. Extract data
  4. If RERA ID provided and page doesn't match → retry DDG with RERA ID

Three passes:
  Pass 1 — all projects not yet attempted
  Pass 2 — URL-not-found retries after DDG cooldown
  Pass 3 — RERA-ID targeted search for projects with rera_id but still mismatching
"""

import random
import re
import time
from .fetch import ddg_search, fetch_page, BROCHURE_RE, close_camoufox_browser
from .extract import extract

# After this many fetches, restart the Camoufox browser (fresh device
# fingerprint) and take a long break. One browser instance handling all
# ~300 requests in a run means one fingerprint accumulates the entire
# night's request volume against a single IP — periodically rotating it
# plus resting makes the traffic look like distinct sessions rather than
# one identity hammering the site for hours straight.
BATCH_SIZE = 15
BATCH_COOLDOWN = 1200  # seconds


def _key(p: dict) -> str:
    return p.get("rera_id") or p["name"]


def _brochure_url(html: str) -> str | None:
    m = BROCHURE_RE.search(html)
    return m.group(0) if m else None


def _clean_name(name: str) -> str:
    name = re.sub(r'\(.*?\)', '', name)
    name = re.sub(r'\bphase[-\s]?\w+\b', '', name, flags=re.IGNORECASE)
    name = re.sub(r'\btower\s+[A-Z\s&,]+$', '', name, flags=re.IGNORECASE)
    return re.sub(r'\s{2,}', ' ', name).strip()


def _find_url_by_name(name: str, city: str, district: str = "") -> str | None:
    # Prefer the district as the location hint when given (more specific than
    # the city — e.g. "Haveli" or "Mulshi" taluka within Pune district),
    # falling back to city.
    hint = district.strip() if district.strip() else city
    clean = _clean_name(name)
    return ddg_search([
        f"{clean} {hint} housing.com",
        f"{name} {hint} housing.com project",
        f"{clean} {city} housing.com",
    ], validate_name=name)


def _find_url_by_rera(rera_id: str, name: str) -> str | None:
    return ddg_search([
        f"{rera_id} housing.com",
        f"{rera_id} {name} housing.com",
    ], validate_name=name)


def _scrape_one(p: dict, city: str, known_url: str | None = None) -> tuple[dict, str | None]:
    """Returns (result_dict, housing_url).

    known_url skips the DDG search — used when retrying a "fetch failed"
    project, where the URL was already correctly found last time and only
    the Housing.com fetch itself needs another attempt."""
    name = p["name"]
    rera_id = p.get("rera_id")
    url = known_url or _find_url_by_name(name, city, p.get("district", ""))
    if not url:
        result = {"input_name": name, "housing_url": None, "error": "URL not found"}
        if rera_id:
            result["rera_id"] = rera_id
        return result, None

    time.sleep(2)
    html = fetch_page(url)
    if not html:
        result = {"input_name": name, "housing_url": url, "error": "fetch failed"}
        if rera_id:
            result["rera_id"] = rera_id
        return result, url

    data = extract(html, rera_id)
    data["input_name"] = name
    data["housing_url"] = url
    data["brochure_url"] = _brochure_url(html)
    if rera_id:
        data["rera_id"] = rera_id
    return data, url


def _run_pass(projects: list, city: str, between: int, progress: dict, save_fn, label: str):
    for i, p in enumerate(projects, 1):
        key = _key(p)
        name = p["name"]
        print(f"\n[{label}] {i}/{len(projects)}  {name[:60]}")

        if i > 1 and (i - 1) % BATCH_SIZE == 0:
            print(f"  -- batch cooldown: {BATCH_COOLDOWN}s, rotating browser fingerprint --")
            close_camoufox_browser()
            time.sleep(BATCH_COOLDOWN)

        prior = progress.get(key, {})
        known_url = prior["housing_url"] if prior.get("error") == "fetch failed" else None
        try:
            data, url = _scrape_one(p, city, known_url)
        except Exception as e:
            # A bug or an unexpected page shape for this one project must not
            # take down the whole run (and with it every project still queued
            # behind it) — record it as an error and keep going.
            print(f"  UNEXPECTED ERROR: {e!r}")
            data, url = {"input_name": name, "error": f"exception: {e!r}"}, None
            if p.get("rera_id"):
                data["rera_id"] = p["rera_id"]
        progress[key] = data
        save_fn(progress)

        if data.get("error"):
            print(f"  {data['error']}")
            time.sleep(5 + random.uniform(0, 5))
            continue

        print(f"  {url}")
        print(f"  rera_match={data.get('rera_match')}  buildings={data.get('buildings')}  "
              f"BHK={data.get('bhk_types')}  price={data.get('price_range')}")

        # Inline RERA retry on mismatch
        if p.get("rera_id") and data.get("rera_match") is False:
            print(f"  RERA mismatch — retrying with RERA ID")
            time.sleep(4)
            rera_url = _find_url_by_rera(p["rera_id"], name)
            if rera_url and rera_url != url:
                time.sleep(2)
                rera_html = fetch_page(rera_url)
                if rera_html:
                    rera_data = extract(rera_html, p["rera_id"])
                    if rera_data.get("rera_match"):
                        rera_data.update({
                            "input_name": name,
                            "housing_url": rera_url,
                            "brochure_url": _brochure_url(rera_html),
                            "rera_id": p["rera_id"],
                        })
                        progress[key] = rera_data
                        save_fn(progress)
                        print(f"  RERA retry matched!")

        time.sleep(between + random.uniform(0, between * 0.6))


def run(projects: list, city: str, rate_limit: dict, progress: dict, save_fn) -> dict:
    between = rate_limit.get("between_projects", 4)
    cooldown = rate_limit.get("ddg_cooldown", 180)

    # Pass 1: not yet attempted
    todo_p1 = [p for p in projects if _key(p) not in progress]
    if todo_p1:
        print(f"\n=== Pass 1: {len(todo_p1)} projects ===")
        _run_pass(todo_p1, city, between, progress, save_fn, "Pass 1")
    else:
        print("Pass 1 already complete.")

    # Pass 2: retry after cooldown — both DDG misses ("URL not found") and
    # Akamai-blocked fetches ("fetch failed"). Fetch failures used to be
    # excluded here, which meant an Akamai 406 permanently dropped a project:
    # it's already in `progress`, so Pass 1 skips it on every future run too.
    todo_p2 = [p for p in projects
               if progress.get(_key(p), {}).get("error") in ("URL not found", "fetch failed")]
    if todo_p2:
        print(f"\n=== Pass 2: {len(todo_p2)} retries — waiting {cooldown}s for DDG cooldown ===")
        time.sleep(cooldown)
        _run_pass(todo_p2, city, between, progress, save_fn, "Pass 2")

    # Pass 3: RERA-ID targeted search for persistent mismatches
    todo_p3 = [
        p for p in projects
        if p.get("rera_id") and (
            progress.get(_key(p), {}).get("rera_match") is False
            or progress.get(_key(p), {}).get("error") == "URL not found"
        )
    ]
    if todo_p3:
        print(f"\n=== Pass 3: {len(todo_p3)} RERA-ID targeted retries ===")
        for p in todo_p3:
            key = _key(p)
            name = p["name"]
            print(f"\n[Pass 3]  {name[:60]}")
            try:
                existing_url = progress.get(key, {}).get("housing_url")
                url = _find_url_by_rera(p["rera_id"], name)
                if not url:
                    print(f"  No URL via RERA ID")
                    time.sleep(5)
                    continue
                if url == existing_url:
                    print(f"  Same URL — skipping")
                    time.sleep(4)
                    continue
                print(f"  {url}")
                time.sleep(2)
                html = fetch_page(url)
                if not html:
                    time.sleep(5)
                    continue
                data = extract(html, p["rera_id"])
                data.update({"input_name": name, "housing_url": url,
                             "brochure_url": _brochure_url(html), "rera_id": p["rera_id"]})
                progress[key] = data
                save_fn(progress)
                print(f"  match={data.get('rera_match')}  BHK={data.get('bhk_types')}  "
                      f"price={data.get('price_range')}")
                time.sleep(between + random.uniform(0, between * 0.6))
            except Exception as e:
                print(f"  UNEXPECTED ERROR: {e!r}")
                time.sleep(5)

    return progress
