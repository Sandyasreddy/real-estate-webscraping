# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project

A scraper that enriches a list of MahaRERA (Maharashtra) housing projects with
data from Housing.com — project URL, developer, unit count, BHK config,
carpet areas, possession date, price range — and verifies the supplied RERA
ID actually appears on the matched page. Forked from
[rav4nn/housing.com-scraper](https://github.com/rav4nn/housing.com-scraper)
(originally built for UP-RERA) and adapted for Maharashtra. See `README.md`
for the full write-up of what changed and why.

## Running it

```bash
pip install -r requirements.txt
python -m camoufox fetch      # one-time: downloads the headless Firefox binary (~500MB)
python pipeline/run_scrape.py                           # uses config/config.yml
python pipeline/run_scrape.py --config config/config.yml
```

There is no test suite — validate changes by running against a handful of
known projects and checking `output/results_verified.csv` /
`output/results_unverified.csv` by hand.

## Architecture (ETL layout)

The repo is organized as an Extract → Transform → Load pipeline:

- `config/` — run config (`config.yml`) and reference input files you supply
  (`projects.csv`, `projects.xlsx`, etc. — see `OUTPUT_PIPELINE.md`).
- `scraper/` — the scraping engine, one cohesive package (its modules call
  each other directly, so it isn't split further):
  - **Extract** — `fetch.py` (the actual page fetch, via Camoufox — a
    patched stealth Firefox, headless, because Housing.com runs Akamai Bot
    Manager with a JS-sensor challenge that plain TLS-impersonation
    (`curl_cffi`) can no longer pass alone; one browser instance is launched
    lazily and reused for the whole run), `discover.py` ("discover" mode:
    paginates Housing.com search results directly), `list_mode.py` ("list"
    mode: finds each known project's Housing.com URL via DuckDuckGo search,
    fetches the page), `brochures.py` (downloads/backfills brochure PDFs),
    `tor_proxy.py` (optional proxy helper).
  - **Transform** — `extract.py`: regex-based field extraction from raw page
    HTML (RERA ID, developer, units, BHK types/areas, possession date, price
    range). MahaRERA IDs match the `P\d{11}` pattern (11 digits after `P`),
    unlike UP-RERA's fixed `UPRERAPRJ\d+` prefix.
  - **Load** — `merge.py`: merges scrape results back into a master
    spreadsheet/CSV.
- `pipeline/` — runnable entrypoints, each a full E→T→L run:
  - `run_scrape.py` — main entry point. Loads YAML config, loads
    `projects_csv` (or inline project list), dispatches to `list_mode` or
    `discover`, writes `results.json/csv`, splits into `results_verified.*` /
    `results_unverified.*`, and maintains `progress.json` for resumable runs.
  - `run_backup_brochures.py` / `run_backup_brochures_batch2.py` — brochure
    PDF backup passes.
  - `run_scrape_urls.py` — scrape a fixed list of already-known project URLs
    directly, skipping DDG search.
  - `run_rera_checker.py` — cross-check RERA IDs against
    realestatechecker.in (no Akamai, plain `requests`).
  - `run_export_xlsx.py` — merges `output/progress.json` back into a copy of
    the master `config/projects.xlsx` spreadsheet.
- `tools/diagnose.py` — standalone network diagnostic, not part of the ETL
  flow itself.
- `output/` — everything every pipeline script writes, generated at runtime.

## Things that matter when touching this code

- **Rate limiting is load-bearing, not a knob to casually tighten.** Akamai
  re-blocks well before 4s between requests; `config/config.yml` comments
  record real-world numbers (45s between projects, ~30 min to clear a same-day
  block). Don't lower `between_projects` or `ddg_cooldown` without a reason.
- **`results_verified.*` vs `results_unverified.*` is a safety boundary**, not
  just a filename split — verified rows are the only ones considered safe to
  merge into a downstream enrichment spreadsheet. Don't collapse this
  distinction.
- **Extraction is regex-over-HTML**, so it's brittle to Housing.com template
  changes. If fields start coming back `null` across many projects (not just
  a few), suspect a template change before suspecting the regex logic itself.
- **Runs are resume-safe** via `progress.json` — re-running
  `python pipeline/run_scrape.py` should pick up where a prior run left off,
  not restart from scratch.
- Long unattended runs (hundreds of projects can take 1.5+ hours) belong on a
  machine that stays up for the duration, not in a throwaway environment.
