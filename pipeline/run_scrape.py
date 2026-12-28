"""
Housing.com Scraper — main ETL entrypoint (Extract -> Transform -> Load)
=========================================================================
Usage: python pipeline/run_scrape.py [--config config/config.yml]

Run from the repo root. This script drives scraper/list_mode.py or
scraper/discover.py (extract raw pages + call scraper/extract.py to
transform them into structured fields), then writes results.json/csv
and the progress.json resume file below (load).
"""

import sys
import os
import json
import csv
import argparse

# Repo root (parent of this file's pipeline/ folder) so `scraper` is importable.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Force UTF-8 stdout (prevents crashes on Windows when printing ₹ symbol)
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import yaml
from scraper import list_mode, discover


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_projects_csv(path: str) -> list[dict]:
    """
    Load list-mode projects from a CSV instead of inline YAML.
    Expected columns: name (required), rera_id (optional), district (optional).
    Extra columns are ignored. Blank rera_id/district become None/"".
    """
    projects = []
    with open(path, encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        required = {"name"}
        if reader.fieldnames is None or not required.issubset(set(reader.fieldnames)):
            print(f"ERROR: {path} must have a 'name' column "
                  f"(found: {reader.fieldnames})")
            sys.exit(1)
        for row in reader:
            name = (row.get("name") or "").strip()
            if not name:
                continue
            rera_id = (row.get("rera_id") or "").strip() or None
            district = (row.get("district") or "").strip()
            p = {"name": name}
            if rera_id:
                p["rera_id"] = rera_id
            if district:
                p["district"] = district
            projects.append(p)
    return projects


def save_progress(progress: dict, path: str):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(list(progress.values()), f, indent=2, ensure_ascii=False)


def save_json(data: list, path: str):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def save_csv(data: list, path: str):
    if not data:
        return
    # Union of keys across all rows, not just row[0] — error rows
    # (e.g. "URL not found") have a different shape than successful
    # scrapes, and with 601 projects some will always fail.
    keys = []
    seen = set()
    for row in data:
        for k in row.keys():
            if k not in seen:
                seen.add(k)
                keys.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for row in data:
            flat = {}
            for k, v in row.items():
                if isinstance(v, list):
                    flat[k] = ", ".join(str(x) for x in v)
                elif isinstance(v, dict):
                    flat[k] = json.dumps(v, ensure_ascii=False)
                else:
                    flat[k] = v
            w.writerow(flat)


def print_summary(results: list):
    total = len(results)
    urls   = sum(1 for r in results if r.get("housing_url"))
    rera   = sum(1 for r in results if r.get("rera_match") is True)
    priced = sum(1 for r in results if r.get("price_range"))
    errors = sum(1 for r in results if r.get("error"))
    print(f"\n{'='*55}")
    print(f"  Total          : {total}")
    print(f"  URLs found     : {urls}  ({urls/total*100:.1f}%)" if total else "")
    print(f"  RERA matched   : {rera}")
    print(f"  Price extracted: {priced}")
    print(f"  Errors/missing : {errors}")
    print(f"{'='*55}")


def main():
    parser = argparse.ArgumentParser(description="Housing.com scraper")
    parser.add_argument("--config", default="config/config.yml", help="Path to config file")
    parser.add_argument("--priority-from", type=int, default=None,
                         help="1-indexed row in the combined project list to start from; "
                              "wraps around to row 1 after reaching the end")
    args = parser.parse_args()

    cfg = load_config(args.config)
    mode = cfg.get("mode", "list")
    output_cfg = cfg.get("output", {})
    output_dir = output_cfg.get("dir", "output").rstrip("/\\")
    output_fmt = output_cfg.get("format", "json")
    rate_limit = cfg.get("rate_limit", {})

    os.makedirs(output_dir, exist_ok=True)
    progress_path = os.path.join(output_dir, "progress.json")
    json_path     = os.path.join(output_dir, "results.json")
    csv_path      = os.path.join(output_dir, "results.csv")

    if mode == "list":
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
        city = cfg.get("city", "noida")

        # Resume from existing progress
        progress: dict = {}
        if os.path.exists(progress_path):
            with open(progress_path, encoding="utf-8") as f:
                records = json.load(f)
            progress = {
                r.get("rera_id") or r.get("input_name"): r
                for r in records
            }
            print(f"Resuming — {len(progress)} records already in progress")

        save_fn = lambda p: save_progress(p, progress_path)
        progress = list_mode.run(projects, city, rate_limit, progress, save_fn)
        results = list(progress.values())

    elif mode == "discover":
        discover_cfg = dict(cfg.get("discover") or {})
        if "city" not in discover_cfg:
            discover_cfg["city"] = cfg.get("city", "noida")
        results = discover.run(discover_cfg, rate_limit)

    else:
        print(f"ERROR: Unknown mode '{mode}'. Use 'list' or 'discover'.")
        sys.exit(1)

    # Save output
    if output_fmt in ("json", "both"):
        save_json(results, json_path)
        print(f"\nSaved → {json_path}")
    if output_fmt in ("csv", "both"):
        save_csv(results, csv_path)
        print(f"Saved → {csv_path}")

    # Split by RERA verification, so it's clear which rows meet a strict
    # "exact registration number found on the source page" admissibility rule
    # and which don't (no rera_id given, mismatch, or fetch/URL error).
    if mode == "list":
        verified = [r for r in results if r.get("rera_match") is True]
        unverified = [r for r in results if r.get("rera_match") is not True]
        if output_fmt in ("csv", "both"):
            save_csv(verified, os.path.join(output_dir, "results_verified.csv"))
            save_csv(unverified, os.path.join(output_dir, "results_unverified.csv"))
            print(f"Saved → {output_dir}/results_verified.csv ({len(verified)} rows)")
            print(f"Saved → {output_dir}/results_unverified.csv ({len(unverified)} rows, needs manual review)")
        if output_fmt in ("json", "both"):
            save_json(verified, os.path.join(output_dir, "results_verified.json"))
            save_json(unverified, os.path.join(output_dir, "results_unverified.json"))
            print(f"Saved → {output_dir}/results_verified.json ({len(verified)} rows)")
            print(f"Saved → {output_dir}/results_unverified.json ({len(unverified)} rows, needs manual review)")

    print_summary(results)


if __name__ == "__main__":
    main()
