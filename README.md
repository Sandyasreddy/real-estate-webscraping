# housing.com-scraper — MahaRERA / Pune adaptation

Forked from [rav4nn/housing.com-scraper](https://github.com/rav4nn/housing.com-scraper) and adapted for
Pune-district MahaRERA project enrichment. No proxy, no API key. URL discovery
stays browser-free (curl_cffi); direct project-page fetches now use a
headless stealth browser (Camoufox) — see below.

## Layout (Extract → Transform → Load)

```
config/      run config (config.yml) + reference input files you supply
             (projects.csv, projects.xlsx, projects_bengaluru.csv, ...)
scraper/     the scraping engine — extract (fetch/discover/list_mode/
             brochures/tor_proxy), transform (extract.py field parsing),
             load (merge.py)
pipeline/    runnable entrypoints — one script per end-to-end run
             (run_scrape.py is the main one; see OUTPUT_PIPELINE.md)
tools/       diagnose.py — standalone network diagnostic, not part of a run
output/      everything a pipeline script writes, generated at runtime
```

See `CLAUDE.md` for the full module-by-module breakdown and
`OUTPUT_PIPELINE.md` for exactly which command produces which output file.

## What changed from the original

| File | Change |
|---|---|
| `scraper/extract.py` | RERA regex changed from UP's `UPRERAPRJ\d+` to MahaRERA's `P\d{11}` (e.g. `P52100012345`). District-prefix digits vary across Maharashtra, so it matches on total digit count rather than a fixed prefix. |
| `scraper/list_mode.py` | Removed hardcoded Noida/Greater Noida hint logic; now uses whatever `district` you supply (taluka, e.g. Haveli, Mulshi) as the search hint, falling back to `city`. |
| `pipeline/run_scrape.py` (was `scrape.py`) | Added `projects_csv` config option to load projects from a CSV instead of typing 601 rows into YAML. Also splits output into `results_verified.*` (RERA ID confirmed on page) and `results_unverified.*` (no RERA ID given, mismatch, or fetch error) so unverified rows are never silently mixed into data you'd merge back into the spreadsheet. |
| `config/config.yml` (was `config.yml`) | Defaults switched to `city: pune`, sample RERA IDs in MahaRERA format, points at `config/projects.csv`. |

Everything else — DuckDuckGo-based URL discovery, three-pass retry logic — is unchanged from upstream. (The original's Chrome TLS impersonation for the direct fetch was later swapped for Camoufox — see below — after Housing.com added a JS-sensor challenge on top of TLS fingerprinting.)

## How it works

**Camoufox for direct Housing.com fetches**
Housing.com runs Akamai Bot Manager. `curl_cffi`'s Chrome TLS impersonation used
to be enough, but Housing.com now also runs Akamai's JS-sensor challenge
(`_abck`/`bm_sz` cookies) — a 406 "Security Alert" page that requires an actual
JS engine to solve, which no amount of TLS/header spoofing can satisfy. Direct
project-page fetches (`fetch_page` in `scraper/fetch.py`) now go through
[Camoufox](https://github.com/daijro/camoufox), a patched stealth Firefox build,
run headless via its sync Playwright-style API. A single browser instance is
launched lazily and reused across the whole run rather than per-request.

Setup needs one extra step beyond `pip install`:
```bash
python -m camoufox fetch
```
This downloads the actual browser binary + GeoIP data (~500MB), which isn't
part of the pip package.

**URL discovery via DuckDuckGo HTML endpoint**
Housing.com's own search is JS-rendered and hard to paginate. The scraper instead POSTs to `https://html.duckduckgo.com/html/` (plain HTML, no JS) and extracts Housing.com project URLs matching `/in/buy/projects/page/`.

**RERA verification (list mode)**
If you provide a `rera_id`, the scraper checks whether it appears verbatim on the fetched page (`rera_match: true/false`). A mismatch triggers a second, more targeted DDG search using the RERA ID directly instead of the project name.

---

## Setup

```bash
pip install -r requirements.txt
python -m camoufox fetch   # downloads the Camoufox browser binary + GeoIP data
```

## Usage

1. Export your 601-row list as a CSV with columns `name,rera_id,district` (see `projects.sample.csv`) and save it as `config/projects.csv` next to `config.yml`.
2. Adjust `config/config.yml` if needed (city, rate limits, output format).
3. Run (from the repo root):

```bash
python pipeline/run_scrape.py
```

Or point at a different config:

```bash
python pipeline/run_scrape.py --config config/my_config.yml
```

## Output

In `output/`:

- `results.json` / `results.csv` — everything scraped, matched or not
- `results_verified.csv` / `.json` — **only** rows where the RERA ID was confirmed on the Housing.com page. Safe to merge into the enrichment spreadsheet under the existing source-admissibility rule.
- `results_unverified.csv` / `.json` — no RERA ID supplied, a mismatch, or a fetch/URL error. Needs manual review before use — don't merge blind.
- `progress.json` — live progress, updated after each project. The run is resume-safe; re-running `python pipeline/run_scrape.py` picks up where it left off.

### Output fields

| Field | Description |
|---|---|
| `housing_url` | URL of the matched Housing.com project page |
| `rera_match` | Whether the supplied RERA ID was found on the page (`null` if none given) |
| `rera_ids_on_page` | All MahaRERA numbers found on the page |
| `page_project_name` | Project name extracted from the page |
| `developer` | Developer name |
| `buildings` | Number of buildings/towers |
| `total_units` | Total residential units |
| `land_area_acres` | Land area in acres |
| `bhk_types` | List of BHK configurations available |
| `bhk_areas_sqft` | Most common carpet area per BHK type |
| `possession_date` | Expected/actual possession date |
| `price_range` | Price range (e.g. `₹85 L - ₹1.2 Cr`) |

`total_units` maps to your Units column and `bhk_types` to Config. There's no Zone or Facing field — those stay on your existing deterministic/dropped approach.

---

## Rate limiting & runtime for 601 projects

Defaults: 4s between projects, 3-minute DDG cooldown before retrying not-found URLs.
At ~4–6s per project including DDG lookup, 601 projects is roughly **1–1.5 hours** for Pass 1 alone, before Pass 2/3 retries on anything that failed. Don't lower `between_projects` much — DDG starts blocking and Housing.com may 429. Run it somewhere it can sit unattended (this environment's process will end with the conversation, so run it on your own machine or a server, not here).

Camoufox page loads (the direct Housing.com fetch) run several seconds slower per project than the old raw `curl_cffi` request did — expect the actual runtime to land above this estimate, not below it.

## Known limitations

- Housing.com is a listing portal, not the MahaRERA source itself — it can lag registration updates or omit newly registered projects entirely. `rera_match: false` doesn't necessarily mean the project isn't real; it may mean Housing.com hasn't listed it, listed it under a different name, or the RERA number isn't rendered on that particular page template.
- DuckDuckGo's HTML endpoint can rate-limit or occasionally change its markup; if URL discovery starts failing across the board (not just individual projects), that's the likely cause.
- Extraction is regex-over-raw-HTML — if Housing.com changes page templates, fields will start coming back `null` rather than erroring, so periodically sanity-check a few known projects against the live page.
