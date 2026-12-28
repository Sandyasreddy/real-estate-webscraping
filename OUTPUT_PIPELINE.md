# Output Pipeline — what each file is for, and how it's rebuilt

This documents the actual code paths in `pipeline/run_scrape.py` / `scraper/*.py` /
`pipeline/run_export_xlsx.py` / `pipeline/run_backup_brochures.py` — not assumptions.
Written after deleting the files listed in **"Deleted files"** below, so you know what
each one did and how to get it back.

Since this was written, the repo was reorganized into an Extract/Transform/Load layout —
`scrape.py` → `pipeline/run_scrape.py`, `backup_brochures.py` → `pipeline/run_backup_brochures.py`,
`export_xlsx.py` → `pipeline/run_export_xlsx.py`, `scrape_urls.py` → `pipeline/run_scrape_urls.py`,
`scrape_rera_checker.py` → `pipeline/run_rera_checker.py`, `diagnose.py` → `tools/diagnose.py`,
`config.yml` → `config/config.yml`. Reference input CSVs/xlsx files (`projects.csv`,
`projects.xlsx`, `projects_bengaluru.csv`) now belong in `config/`. The code paths and file
names described below are otherwise unchanged — only their folder moved.

---

## 1. Deleted files — what they were, and how to regenerate them

### `config/projects_bengaluru.csv`
**What it was:** The list-mode input for the 35-project Bengaluru batch — columns
`name,rera_id,district`, loaded by `load_projects_csv()` in `pipeline/run_scrape.py`.
**How it's used:** Read once at startup when `projects_csv:` in a config file points at it.
**To regenerate:** Recreate the CSV with the same columns, placed at `config/projects_bengaluru.csv`,
and point `projects_csv:` in your config file at it. A *new* run of
`python pipeline/run_scrape.py --config config/config.yml` will fail at the "No projects found"
check in `run_scrape.py` without it.

### `output/progress.json`
**What it was:** The resumable cache — **the only file `list_mode.run()` actually reads
back in** to decide what still needs scraping. Keyed by `rera_id` (or project name if no
RERA ID was given). Written after *every single project*, not just at the end.
**How it's used:** On each run, `run_scrape.py` loads it, and any project whose key is already
present is skipped in Pass 1. This is what makes `python pipeline/run_scrape.py` resume-safe
after a kill/crash/interrupt.
**Effect of deleting it:** The next run starts completely from scratch — no project is
considered "already done," regardless of whether it was actually scraped before.
**How it's regenerated:** Automatically, the moment you run `run_scrape.py` again — it's
created fresh and rebuilt project-by-project as the run progresses.

### `output/results.json` / `output/results.csv`
**What they were:** A flat dump of every record currently in `progress.json` (success,
error, or unverified) — written once at the *end* of a run by `run_scrape.py`'s `save_json`/
`save_csv`. Format is controlled by `output.format` in the config (`json`/`csv`/`both`).
**How regenerated:** Automatically, at the end of any `run_scrape.py` run — these are pure
exports of `progress.json`'s current state, not independently-tracked data.

### `output/results_verified.csv` / `.json` and `output/results_unverified.csv` / `.json`
**What they were:** `results.*` split by `rera_match`:
- `results_verified.*` — rows where `rera_match is True` (the supplied RERA ID was found
  verbatim on the matched Housing.com page). Per the README, these are "safe to merge into
  the enrichment spreadsheet under the existing source-admissibility rule."
- `results_unverified.*` — everything else: no RERA ID given, a mismatch, or a fetch/URL
  error. Needs manual review before use.
**How regenerated:** Automatically, same as `results.*` — computed from `progress.json` at
the end of every `run_scrape.py` run (see `run_scrape.py`'s `main()`, the "Save output" section).

### `output/urls.json`
**What it was:** A simple `{project_name: housing_url}` map, maintained only by
`run_backup_brochures.py` (not by `run_scrape.py`/`list_mode.py` directly) — seeded from every
`housing_url` already known in `progress.json`, so a resolved URL is preserved even for
projects the brochure run hasn't reached yet.
**How regenerated:** Automatically, the next time `run_backup_brochures.py` is run — it reseeds
from `progress.json` on every save.

### `output/brochure_urls.csv` / `.json`
**What they were:** Output of `python pipeline/run_backup_brochures.py --urls-only` — per-project
brochure PDF link (`brochure_url`) found on the Housing.com page, **without** downloading
the PDF bytes. Reuses `housing_url` from `progress.json` where available instead of
re-running DDG searches.
**How regenerated:** `python pipeline/run_backup_brochures.py --urls-only --config <config>`.

### `output/output.csv` / `output/output.json`
**What they were:** The final **deduped, merged** view — built by `scraper/merge.py`'s
`build_output()`, which folds together `progress.json`, `brochures.json`,
`brochure_urls.json`, and `urls.json` into one record per project (deduped by normalized
project name, not RERA ID — see the note in `merge.py` about early inconsistent keys).
"Richest data wins" per field: if one source has a value and another has it blank, the
non-blank one is kept.
**How regenerated:** Automatically, every time `run_backup_brochures.py` finishes a save
(`merge.save_output(output_dir)` is called in its `save_fn`) — or manually via:
```python
from scraper import merge
merge.save_output("output")
```

---

## 2. Previously-missing files (not deleted by me — already absent when I first inspected the repo)

These existed in the original repo listing but were gone before I touched anything. Noting
their purpose for completeness, since they're part of the same pipeline:

- **`config/projects.csv`** — the full 601-row Pune/Nagpur input list (`projects_csv:` target in
  `config/config.yml`).
- **`projects_284.csv`** — per `config.yml`'s own comments, the 353 rows (of the original
  601→353+284 split) that were *missing* `units`/`config` fields; the other 284 already-complete
  rows didn't need re-scraping. The `_284` name refers to that already-complete subset. If
  recreated, it belongs in `config/` alongside `projects.csv`.
- **`config_284.yml`** — presumably a config pointed at `projects_284.csv` for a separate
  run against just that subset (never read by me — gone before inspection). If recreated,
  it belongs in `config/` alongside `config.yml`.
- **`config/projects.xlsx`** — the original master enrichment spreadsheet (source for
  `pipeline/run_export_xlsx.py`, sheet name `"projects"`, columns including `rera_number`,
  `project_name`, `units`, `config`, `price`, `price_per_sqft`, `amenities`).
- **`output/projects_filled.xlsx`** — `run_export_xlsx.py`'s output: a *copy* of
  `config/projects.xlsx` with only originally-empty cells filled in from `progress.json`
  (never overwrites existing values), plus two new appended columns (`housing_url`,
  `brochure_url`).
- **`brochure_urls_by_rera.csv`** — a RERA-ID-keyed brochure URL reference (distinct from
  `output/brochure_urls.csv`, which is keyed differently per `run_backup_brochures.py`'s
  `_key()` logic — `rera_id or input_name`).

If you still have `projects.xlsx`, place it at `config/projects.xlsx` and
`run_export_xlsx.py` will regenerate `output/projects_filled.xlsx` from it + whatever is in
`output/progress.json` at the time. Without the original `projects.xlsx`, that step can't
run — there's no fallback source for the master sheet's existing columns, by design
(`run_export_xlsx.py` never invents the base data, only fills gaps).

---

## 3. How a run saves its final output, end to end

### `python pipeline/run_scrape.py --config <config>` (the core run)

```
1. Load config → projects (inline `projects:` + `projects_csv:` combined)
2. Load output/progress.json if present → resume
3. list_mode.run():
     Pass 1 — every project not yet in progress
     Pass 2 — retry "URL not found" / "fetch failed" after `ddg_cooldown` seconds
     Pass 3 — RERA-ID-targeted retry for persistent mismatches
   → progress.json is written after EVERY project (resume-safe at any point)
4. At the end:
     results = list(progress.values())
     → results.json / results.csv           (per `output.format`)
     → results_verified.*  (rera_match is True)
     → results_unverified.* (everything else)
5. print_summary() — totals, URLs found, RERA matched, price extracted, errors
```

Nothing here touches `output.json`/`output.csv` (the *merged* view) or `urls.json` —
those are only produced by `run_backup_brochures.py` and `merge.py`.

### `python pipeline/run_backup_brochures.py [--config <config>] [--urls-only] [--between N]` (brochure pass)

```
1. Load same config/projects as run_scrape.py
2. Load output/progress.json (read-only source of already-resolved housing_url)
3. Load output/{brochures|brochure_urls}.json if present → resume
4. Seed output/urls.json from every housing_url in progress.json
5. brochures.run() — for each project:
     reuse housing_url from progress.json if known, else DDG search
     fetch_page_scrolled() (brochure link is lazy-loaded on scroll)
     find brochure_url via BROCHURE_RE
     if download=True: fetch_binary() → save PDF to brochures/<rera_id-or-name>.pdf
   → saves after EVERY project via save_fn:
       - output/{brochures|brochure_urls}.json / .csv
       - output/urls.json (if changed)
       - merge.save_output("output") → output/output.json + output/output.csv
```

### `python pipeline/run_export_xlsx.py` (spreadsheet merge-back)

```
1. Load output/progress.json
2. Build lookup by rera_id and by normalized project name,
   preferring the more "complete" record when duplicates exist
3. Copy config/projects.xlsx → output/projects_filled.xlsx (never touches the original)
4. For each row in the "projects" sheet:
     fill ONLY empty cells for: units, config, price, price_per_sqft, amenities
     never touches: rera_number, project_name, project_type, asset_type, facing, zone
     append housing_url / brochure_url as new columns if not already filled
5. Save output/projects_filled.xlsx, print a per-field fill count + match count
```
Requires `config/projects.xlsx` to exist as the source sheet — see note above, it's currently missing.

---

## 4. Quick reference — which command produces which file

| Command | Produces |
|---|---|
| `python pipeline/run_scrape.py --config config/X.yml` | `output/progress.json`, `output/results.*`, `output/results_verified.*`, `output/results_unverified.*` |
| `python pipeline/run_backup_brochures.py --config config/X.yml` | `output/brochures.json/csv`, `output/urls.json`, `output/output.json/csv`, PDF files in `output/brochures/` |
| `python pipeline/run_backup_brochures.py --config config/X.yml --urls-only` | `output/brochure_urls.json/csv`, `output/urls.json`, `output/output.json/csv` (no PDFs) |
| `python pipeline/run_export_xlsx.py` | `output/projects_filled.xlsx` (requires `config/projects.xlsx`) |

All of the above are resumable — re-running any of them picks up from whatever that
command's own progress/output file currently contains, and nothing here overwrites your
original input files (now expected under `config/`: `projects*.csv`, `projects.xlsx`).
