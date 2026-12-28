"""
Brochure backup — download each project's PDF brochure from Housing.com's
S3 asset bucket alongside the scraped data.

Reuses whatever housing_url list_mode has already resolved (from
output/progress.json) instead of re-running DDG searches for projects
we've already located. Only projects missing a URL fall back to DDG.

Saves incrementally via save_fn (like list_mode's progress.json) — Akamai's
block on project pages reasserts itself after only a couple of requests even
with long delays between them, so a run here is likely to be interrupted and
resumed rather than complete in one shot.
"""

import os
import re
import time

from .fetch import fetch_page_scrolled, fetch_binary, BROCHURE_RE
from .list_mode import _find_url_by_name, _key


def _safe_filename(name: str, rera_id: str | None) -> str:
    base = rera_id or name
    base = re.sub(r'[^A-Za-z0-9]+', '_', base).strip('_')
    return (base[:80] or "project") + ".pdf"


def run(projects: list, city: str, rate_limit: dict, progress: dict, out: dict,
        brochure_dir: str, download: bool = True, save_fn=None,
        between_override: float | None = None) -> list[dict]:
    """
    progress: list_mode's resolved-URL cache (read-only source of housing_url).
    out: this run's own resumable results, keyed by _key(p) — mutated in place
         and passed to save_fn after every project so a kill/restart resumes
         instead of losing everything.
    download=False skips fetching/saving the actual PDF bytes and only
    records the brochure_url found on each project page.
    """
    if download:
        os.makedirs(brochure_dir, exist_ok=True)
    between = between_override if between_override is not None else rate_limit.get("between_projects", 4)

    todo = [p for p in projects if not out.get(_key(p), {}).get("brochure_url")]
    already_done = len(projects) - len(todo)
    if already_done:
        print(f"Resuming — {already_done} already have a brochure_url, {len(todo)} left")

    def _finish(key: str, entry: dict):
        out[key] = entry
        if save_fn:
            save_fn(out)
        time.sleep(between)

    for i, p in enumerate(todo, 1):
        name = p["name"]
        rera_id = p.get("rera_id")
        key = _key(p)
        print(f"\n[{i}/{len(todo)}] {name[:60]}")

        # Start from list_mode's already-scraped project details (developer,
        # buildings, bhk_types, price_range, ...) so the brochure output
        # carries both the URL and the full record, not just the bare url.
        prior = progress.get(key, {})
        entry = {k: v for k, v in prior.items() if k != "error"}
        entry.update({"input_name": name, "rera_id": rera_id,
                       "housing_url": prior.get("housing_url"),
                       "brochure_url": None, "brochure_file": None})

        url = entry["housing_url"] or out.get(key, {}).get("housing_url")
        if not url:
            url = _find_url_by_name(name, city, p.get("district", ""))
            time.sleep(2)
        if not url:
            print("  URL not found")
            entry["error"] = "URL not found"
            _finish(key, entry)
            continue
        entry["housing_url"] = url

        html = fetch_page_scrolled(url)
        if not html:
            print("  fetch failed")
            entry["error"] = "fetch failed"
            _finish(key, entry)
            continue

        m = BROCHURE_RE.search(html)
        if not m:
            print("  no brochure link found on page")
            entry["error"] = "no brochure on page"
            _finish(key, entry)
            continue

        brochure_url = m.group(0)
        entry["brochure_url"] = brochure_url

        if not download:
            print(f"  brochure_url -> {brochure_url}")
            _finish(key, entry)
            continue

        pdf_bytes = fetch_binary(brochure_url)
        if not pdf_bytes:
            print("  brochure download failed")
            entry["error"] = "brochure download failed"
            _finish(key, entry)
            continue

        dest = os.path.join(brochure_dir, _safe_filename(name, rera_id))
        with open(dest, "wb") as f:
            f.write(pdf_bytes)
        entry["brochure_file"] = dest
        print(f"  saved -> {dest}  ({len(pdf_bytes)} bytes)")
        _finish(key, entry)

    return list(out.values())
