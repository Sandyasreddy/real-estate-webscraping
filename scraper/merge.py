"""
Merge every output file we've produced (progress.json, brochures.json,
brochure_urls.json, urls.json) into one deduped output.json — one record
per project, richest data wins on every field.

Dedup key is the normalized project name, not rera_id — some early
progress.json rows were written under different keys for the same project
name depending on whether a rera_id was known at scrape time, which produced
literal duplicate rows for the same project in that file.
"""

import json
import os
import re


def _norm_name(name: str) -> str:
    return re.sub(r'\s+', ' ', (name or "").strip().lower())


def _is_empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _load_records(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        # urls.json shape: {name: url}
        return [{"input_name": name, "housing_url": url} for name, url in data.items()]
    return data


def build_output(output_dir: str) -> list[dict]:
    sources = [
        os.path.join(output_dir, "progress.json"),
        os.path.join(output_dir, "brochures.json"),
        os.path.join(output_dir, "brochure_urls.json"),
        os.path.join(output_dir, "urls.json"),
    ]

    merged: dict[str, dict] = {}
    for path in sources:
        for r in _load_records(path):
            key = _norm_name(r.get("input_name"))
            if not key:
                continue
            if key not in merged:
                merged[key] = dict(r)
                continue
            existing = merged[key]
            for field, val in r.items():
                if _is_empty(val):
                    continue
                if _is_empty(existing.get(field)):
                    existing[field] = val
            # A record with no error (or a later success) clears a stale error
            if not r.get("error") and existing.get("error"):
                existing.pop("error", None)

    return list(merged.values())


def save_output(output_dir: str) -> str:
    from scrape import save_json, save_csv  # local import — avoid a circular import at module load

    results = build_output(output_dir)
    out_json = os.path.join(output_dir, "output.json")
    out_csv = os.path.join(output_dir, "output.csv")
    save_json(results, out_json)
    save_csv(results, out_csv)
    return out_json
