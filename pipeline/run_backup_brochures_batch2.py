"""
Brochure backup for the Bengaluru batch-2 run (11 new projects).

Same as run_backup_brochures.py but scopes the brochure directory under
output_bengaluru_batch2/ instead of the shared top-level ./brochures,
so this batch doesn't mix into the 35-project batch's files.

NOTE: this batch's own config (config_bengaluru_batch2.yml) was removed in a
later cleanup of one-off run configs — config/config.yml (the one config kept)
is used below instead. Point --config at your own file if you recreate one.

Usage: python pipeline/run_backup_brochures_batch2.py
"""

import sys
import os
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from run_scrape import load_config, load_projects_csv, save_json, save_csv
from scraper import brochures, merge


def main():
    config_path = "config/config.yml"
    cfg = load_config(config_path)
    city = cfg.get("city", "bangalore")
    rate_limit = cfg.get("rate_limit", {})
    output_cfg = cfg.get("output", {})
    output_dir = output_cfg.get("dir", "output_bengaluru_batch2").rstrip("/\\")
    brochure_dir = os.path.join(output_dir, "brochures")

    projects = list(cfg.get("projects") or [])
    projects_csv = cfg.get("projects_csv")
    if projects_csv:
        csv_projects = load_projects_csv(projects_csv)
        print(f"Loaded {len(csv_projects)} projects from {projects_csv}")
        projects.extend(csv_projects)
    if not projects:
        print("ERROR: No projects found.")
        sys.exit(1)

    progress_path = os.path.join(output_dir, "progress.json")
    progress = {}
    if os.path.exists(progress_path):
        with open(progress_path, encoding="utf-8") as f:
            records = json.load(f)
        progress = {r.get("rera_id") or r.get("input_name"): r for r in records}
        print(f"Loaded {len(progress)} existing records from {progress_path} "
              f"(reusing known housing_urls)")

    out_json_path = os.path.join(output_dir, "brochures.json")
    out_csv_path = os.path.join(output_dir, "brochures.csv")

    out = {}
    if os.path.exists(out_json_path):
        with open(out_json_path, encoding="utf-8") as f:
            records = json.load(f)
        out = {r.get("rera_id") or r.get("input_name"): r for r in records}
        print(f"Loaded {len(out)} existing records from {out_json_path} (resuming)")

    os.makedirs(output_dir, exist_ok=True)

    def save_fn(current: dict):
        results = list(current.values())
        save_json(results, out_json_path)
        save_csv(results, out_csv_path)
        merge.save_output(output_dir)

    results = brochures.run(projects, city, rate_limit, progress, out, brochure_dir,
                             download=True, save_fn=save_fn, between_override=45)

    save_fn(out)
    print(f"\nSaved -> {out_json_path}")
    print(f"Saved -> {out_csv_path}")
    print(f"Saved -> {output_dir}/output.json (merged, deduped)")

    total = len(results)
    found = sum(1 for r in results if r.get("brochure_url"))
    downloaded = sum(1 for r in results if r.get("brochure_file"))
    print(f"\n{'='*55}")
    print(f"  Total projects     : {total}")
    print(f"  Brochure URLs found: {found}")
    print(f"  Brochures saved    : {downloaded}")
    print(f"  Missing/failed     : {total - found}")
    print(f"{'='*55}")


if __name__ == "__main__":
    main()
