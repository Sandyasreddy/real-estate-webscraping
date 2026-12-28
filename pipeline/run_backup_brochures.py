"""
Backup Housing.com project brochures (PDF) for every project in the
configured projects_csv. LOAD-stage companion to run_scrape.py — reuses the
extract/transform helpers from run_scrape.py and scraper/brochures.py.

Usage: python pipeline/run_backup_brochures.py [--config config/config.yml] [--urls-only] [--between N]

Reuses housing_url already resolved in output/progress.json where available,
so it doesn't re-run DDG searches for projects list_mode has already found.
Resumable — re-running skips projects that already have a brochure_url in
the output file from a prior (possibly interrupted) run.
"""

import sys
import os
import json
import argparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from run_scrape import load_config, load_projects_csv, save_json, save_csv
from scraper import brochures, merge
from scraper.list_mode import _key


def main():
    parser = argparse.ArgumentParser(description="Housing.com brochure backup")
    parser.add_argument("--config", default="config/config.yml", help="Path to config file")
    parser.add_argument("--urls-only", action="store_true",
                         help="Only record brochure_url per project — skip downloading PDF bytes")
    parser.add_argument("--between", type=float, default=45,
                         help="Seconds between project fetches (default 45 — Housing.com's "
                              "Akamai bot manager reasserts its block after just a couple of "
                              "requests, well before config.yml's 4s default is enough)")
    parser.add_argument("--priority-from", type=int, default=None,
                         help="1-indexed row in the combined project list to start from; "
                              "wraps around to row 1 after reaching the end")
    args = parser.parse_args()

    cfg = load_config(args.config)
    city = cfg.get("city", "noida")
    rate_limit = cfg.get("rate_limit", {})
    output_cfg = cfg.get("output", {})
    output_dir = output_cfg.get("dir", "output").rstrip("/\\")
    brochure_dir = "brochures"

    projects = list(cfg.get("projects") or [])
    projects_csv = cfg.get("projects_csv")
    if projects_csv:
        csv_projects = load_projects_csv(projects_csv)
        print(f"Loaded {len(csv_projects)} projects from {projects_csv}")
        projects.extend(csv_projects)
    if not projects:
        print("ERROR: No projects found. Set 'projects:' in config.yml "
              "and/or 'projects_csv: path.csv'.")
        sys.exit(1)

    if args.priority_from and args.priority_from > 1:
        idx = max(0, min(args.priority_from - 1, len(projects)))
        projects = projects[idx:] + projects[:idx]
        print(f"Reordered — starting from row {args.priority_from}, "
              f"wrapping to row 1 after the end")

    progress_path = os.path.join(output_dir, "progress.json")
    progress = {}
    if os.path.exists(progress_path):
        with open(progress_path, encoding="utf-8") as f:
            records = json.load(f)
        progress = {r.get("rera_id") or r.get("input_name"): r for r in records}
        print(f"Loaded {len(progress)} existing records from {progress_path} "
              f"(reusing known housing_urls)")

    out_name = "brochure_urls" if args.urls_only else "brochures"
    out_json_path = os.path.join(output_dir, f"{out_name}.json")
    out_csv_path = os.path.join(output_dir, f"{out_name}.csv")

    out = {}
    if os.path.exists(out_json_path):
        with open(out_json_path, encoding="utf-8") as f:
            records = json.load(f)
        out = {r.get("rera_id") or r.get("input_name"): r for r in records}
        print(f"Loaded {len(out)} existing records from {out_json_path} (resuming)")

    os.makedirs(output_dir, exist_ok=True)

    urls_path = os.path.join(output_dir, "urls.json")
    urls_map = {}
    if os.path.exists(urls_path):
        with open(urls_path, encoding="utf-8") as f:
            urls_map = json.load(f)

    # Seed from every housing_url already known in progress.json, even for
    # projects this brochure run hasn't reached yet — a known URL is useful
    # on its own before we ever get through Akamai to fetch the page.
    seeded = 0
    for r in progress.values():
        name, url = r.get("input_name"), r.get("housing_url")
        if name and url and urls_map.get(name) != url:
            urls_map[name] = url
            seeded += 1
    if seeded:
        save_json(urls_map, urls_path)
        print(f"Seeded {seeded} housing_url(s) into {urls_path} from progress.json")

    def save_fn(current: dict):
        results = list(current.values())
        save_json(results, out_json_path)
        save_csv(results, out_csv_path)

        changed = False
        for r in results:
            name, url = r.get("input_name"), r.get("housing_url")
            if name and url and urls_map.get(name) != url:
                urls_map[name] = url
                changed = True
        if changed:
            save_json(urls_map, urls_path)

        merge.save_output(output_dir)

    results = brochures.run(projects, city, rate_limit, progress, out, brochure_dir,
                             download=not args.urls_only, save_fn=save_fn,
                             between_override=args.between)

    save_fn(out)
    print(f"\nSaved -> {out_json_path}")
    print(f"Saved -> {out_csv_path}")
    print(f"Saved -> {urls_path}")
    print(f"Saved -> {output_dir}/output.json (merged, deduped)")

    total = len(results)
    found = sum(1 for r in results if r.get("brochure_url"))
    downloaded = sum(1 for r in results if r.get("brochure_file"))
    print(f"\n{'='*55}")
    print(f"  Total projects     : {total}")
    print(f"  Brochure URLs found: {found}")
    if not args.urls_only:
        print(f"  Brochures saved    : {downloaded}")
    print(f"  Missing/failed     : {total - found}")
    print(f"{'='*55}")


if __name__ == "__main__":
    main()
