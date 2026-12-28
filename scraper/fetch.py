"""
HTTP helpers — curl_cffi Chrome TLS impersonation + DuckDuckGo search.

Why curl_cffi?
  Housing.com uses Akamai Bot Manager. Standard requests returns HTTP 406.
  curl_cffi impersonates a real Chrome TLS fingerprint, bypassing the check
  without needing a browser or proxy.

Why DuckDuckGo HTML endpoint?
  Housing.com's own search is heavily JS-rendered. DDG returns plain HTML
  with project page URLs we can extract directly via regex.
"""

import atexit
import re
import time
import urllib.parse
from curl_cffi import requests as cf

IMPERSONATE = "chrome146"

HOUSING_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
DDG_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "Accept": "text/html,*/*",
}

PROJECT_URL_RE = re.compile(
    # Housing.com has used (and apparently still flips between) two URL
    # shapes for a project page:
    #   housing.com/buy-{slug}-pid-{numeric id}          <- flat scheme
    #   housing.com/in/buy/projects/page/{numeric id}-{slug}  <- directory scheme
    # As of Oct 2026, live DDG results for Bengaluru projects are coming back
    # almost exclusively in the directory shape (reconfirmed directly against
    # run_bengaluru_new.log — every real project hit matched that pattern,
    # zero matched the flat '-pid-' shape), so both must be accepted or every
    # search looks like "URL not found" despite the URL being right there.
    #   housing.com/buy-projects-by-{builder}-bid-{id}   <- builder listing, skip
    #   housing.com/rent-{slug}-rpid-{id}                <- rent listing, skip
    # Matching on '-pid-\d+' (not '-bid-') and on '/projects/page/\d+-' is
    # what excludes builder/rent pages for both shapes.
    r'https?://(?:[a-zA-Z0-9-]+\.)?housing\.com/buy-[a-zA-Z0-9-]+-pid-\d+'
    r'|https?://(?:[a-zA-Z0-9-]+\.)?housing\.com/in/buy/projects/page/\d+-[a-zA-Z0-9-]+'
)
NAV_SUFFIX_RE = re.compile(
    r'/(reviews|photos|floor-plan|amenities|overview|gallery).*$'
)
# DDG's html endpoint wraps every outbound result in a redirect:
#   https://duckduckgo.com/l/?uddg=<url-encoded-destination>&rut=...
# The real destination sits percent-encoded inside 'uddg' (https%3A%2F%2F...),
# not as a literal 'https://...' substring — PROJECT_URL_RE alone never
# matches it even when the result is right there in the page.
UDDG_RE = re.compile(r'uddg=([^&"]+)')
# Broad catch-all for diagnostics only — any housing.com URL, any path,
# any (or no) subdomain, so we can see actual link shapes DDG is returning
# even when they don't match the strict project-page pattern above.
HOUSING_ANY_RE = re.compile(r'https?://(?:[a-zA-Z0-9-]+\.)?housing\.com[^\s"\'<>]*')
# Brochure PDFs are linked directly off each project page from Housing.com's
# own asset bucket, e.g.:
#   https://housing-is-01.s3.ap-southeast-1.amazonaws.com/<hash>/<hash>/original.pdf
# The numeric bucket suffix and region aren't fixed, so match the shape
# rather than one literal bucket name.
BROCHURE_RE = re.compile(
    r'https?://housing-is-\d+\.s3\.[a-z0-9-]+\.amazonaws\.com/[^\s"\'<>]+?\.pdf',
    re.IGNORECASE
)


def extract_ddg_result_url(html: str) -> str | None:
    """Find the first Housing.com project URL in a DDG HTML results page,
    decoding redirect-wrapped links first and falling back to a direct
    (unwrapped) match in case DDG ever serves one plain."""
    for enc in UDDG_RE.findall(html):
        decoded = urllib.parse.unquote(enc)
        m = PROJECT_URL_RE.search(decoded)
        if m:
            return NAV_SUFFIX_RE.sub("", m.group(0))
    direct = PROJECT_URL_RE.findall(html)
    if direct:
        return NAV_SUFFIX_RE.sub("", direct[0])
    return None


def diagnose_housing_mentions(html: str, max_items: int = 3) -> None:
    """Print ground-truth context when housing.com is mentioned but nothing
    matched the strict project-page pattern — actual surrounding text and
    decoded uddg values, so the real link shape is visible instead of guessed."""
    lower = html.lower()
    idx = 0
    found = 0
    while found < max_items:
        pos = lower.find("housing.com", idx)
        if pos == -1:
            break
        start = max(0, pos - 120)
        end = min(len(html), pos + 120)
        print(f"    context @ {pos}: ...{html[start:end]!r}...")
        idx = pos + len("housing.com")
        found += 1
    if found == 0:
        print("    (no literal 'housing.com' substring found at all)")

    any_direct = HOUSING_ANY_RE.findall(html)
    if any_direct:
        print(f"    direct housing.com URL(s) seen (first 3 of {len(any_direct)}): "
              f"{any_direct[:3]}")

    uddg_vals = UDDG_RE.findall(html)
    print(f"    {len(uddg_vals)} uddg= redirect param(s) found on page")
    shown = 0
    for enc in uddg_vals:
        decoded = urllib.parse.unquote(enc)
        if "housing" in decoded.lower() and shown < max_items:
            print(f"    decoded uddg → {decoded!r}")
            shown += 1
    if uddg_vals and shown == 0:
        print(f"    none of the uddg values mention 'housing' — "
              f"sample decoded value: {urllib.parse.unquote(uddg_vals[0])!r}")


_camoufox_cm = None
_camoufox_browser = None


def _get_camoufox_browser():
    """Lazily launch a persistent Camoufox (stealth Firefox) instance and
    reuse it across fetch_page calls — launching per-request would add
    several seconds per project. Closed automatically at process exit."""
    global _camoufox_cm, _camoufox_browser
    if _camoufox_browser is None:
        from camoufox.sync_api import Camoufox
        _camoufox_cm = Camoufox(headless=True, geoip=True, humanize=True, os="windows")
        _camoufox_browser = _camoufox_cm.__enter__()
        atexit.register(close_camoufox_browser)
    return _camoufox_browser


def close_camoufox_browser():
    global _camoufox_cm, _camoufox_browser
    if _camoufox_cm is not None:
        try:
            _camoufox_cm.__exit__(None, None, None)
        except Exception:
            pass
        _camoufox_cm = None
        _camoufox_browser = None


DDG_REFERER = "https://html.duckduckgo.com/html/"

# Akamai's behavioral-challenge interstitial ("Sensor Compute Challenge") —
# served with HTTP 200, so status-code checks alone treat it as a successful
# fetch. Confirmed directly (Oct 2026) against a page that returned exactly
# this shell instead of project content: a tiny (~2.7KB) document containing
# these markers, with the real page replacing it only once a client-side JS
# challenge resolves. The old 1500ms post-load wait was not nearly enough —
# this waits longer and re-checks, rather than capturing the shell as-is.
AKAMAI_CHALLENGE_MARKERS = (
    "sec-if-cpt-container",
    "sec-bc-text-container",
    "scf-akamai-protected-by",
)


def _is_challenge_page(html: str) -> bool:
    return any(m in html for m in AKAMAI_CHALLENGE_MARKERS)


def fetch_page(url: str, retries: int = 2) -> str | None:
    """Fetch a Housing.com page via Camoufox.

    curl_cffi's Chrome TLS impersonation alone stopped working — Housing.com
    now serves a 406 "Security Alert" page backed by Akamai's JS sensor
    challenge (_abck/bm_sz cookies), which requires an actual JS engine to
    solve. Camoufox is a real (patched) Firefox, so it satisfies the sensor
    without the CDP/automation artifacts a plain headless Chromium leaks.
    """
    for attempt in range(retries + 1):
        page = None
        try:
            browser = _get_camoufox_browser()
            page = browser.new_page()
            # These URLs are genuinely discovered via a DDG search — arriving
            # with no referer at all (the previous behavior) is itself an
            # unusual way to land on a deep listing page and an easy signal
            # to score against; a real visitor clicks through from search.
            resp = page.goto(url, timeout=25000, wait_until="domcontentloaded",
                              referer=DDG_REFERER)
            status = resp.status if resp else None
            if status == 200:
                # give any post-load sensor/redirect challenge a moment to resolve
                page.wait_for_timeout(1500)
                html = page.content()
                if _is_challenge_page(html):
                    # Challenge shell, not the real page — give the client-side
                    # solve more time (it replaces the DOM in place once it
                    # passes) and check again before giving up on this attempt.
                    print("  Akamai behavioral challenge detected — waiting for it to resolve")
                    page.wait_for_timeout(8000)
                    html = page.content()
                    if _is_challenge_page(html):
                        print("  challenge did not resolve")
                        time.sleep(30)
                        continue
                return html
            print(f"  HTTP {status}")
            if status in (429, 503, 406):
                # 406 is Akamai Bot Manager pushing back, not a real client
                # error — retrying instantly (the old behavior) just hits it
                # 3x back-to-back with no chance to cool down.
                time.sleep(30)
        except Exception as e:
            print(f"  Fetch error (attempt {attempt + 1}): {e}")
            time.sleep(10)
        finally:
            if page is not None:
                page.close()
    return None


def fetch_page_scrolled(url: str, retries: int = 2, scroll_steps: int = 8,
                         pause_ms: int = 700) -> str | None:
    """Like fetch_page, but scrolls down the page in steps first.

    The brochure PDF link isn't in the initial DOM — it's rendered further
    down the page (lazy-loaded on scroll-into-view), confirmed by comparing
    a plain fetch_page() HTML dump against what actually shows up in browser
    dev tools. Only used by the brochure backup script; the main scrape's
    fetch_page stays fast and unscrolled since it doesn't need this section.
    """
    for attempt in range(retries + 1):
        page = None
        try:
            browser = _get_camoufox_browser()
            page = browser.new_page()
            resp = page.goto(url, timeout=25000, wait_until="domcontentloaded",
                              referer=DDG_REFERER)
            status = resp.status if resp else None
            if status == 200:
                page.wait_for_timeout(1500)
                height = page.evaluate("document.body.scrollHeight")
                for step in range(1, scroll_steps + 1):
                    page.evaluate(f"window.scrollTo(0, {height} * {step} / {scroll_steps})")
                    page.wait_for_timeout(pause_ms)
                    # page height can grow as more content lazy-loads in
                    height = page.evaluate("document.body.scrollHeight")
                page.wait_for_timeout(1000)
                return page.content()
            print(f"  HTTP {status}")
            if status in (429, 503, 406):
                time.sleep(30)
        except Exception as e:
            print(f"  Fetch error (attempt {attempt + 1}): {e}")
            time.sleep(10)
        finally:
            if page is not None:
                page.close()
    return None


def fetch_binary(url: str, retries: int = 2) -> bytes | None:
    """Download a binary asset (brochure PDF) from Housing.com's S3 bucket.

    S3 isn't behind Akamai like the main site, so no Chrome impersonation
    or special headers are needed here."""
    for attempt in range(retries + 1):
        try:
            resp = cf.get(url, timeout=30)
            if resp.status_code == 200:
                return resp.content
            print(f"  Brochure HTTP {resp.status_code}")
        except Exception as e:
            print(f"  Brochure fetch error (attempt {attempt + 1}): {e}")
        time.sleep(5)
    return None


_NAME_STOPWORDS = {"and", "the", "phase"}


def _name_tokens(name: str) -> list[str]:
    return [t for t in re.findall(r"[a-zA-Z]{3,}", name.lower())
            if t not in _NAME_STOPWORDS]


def _url_matches_name(url: str, name: str) -> bool:
    """
    Sanity-check that a DDG-matched URL is plausibly the right project,
    not an unrelated listing DDG happened to return. Confirmed necessary
    directly: a real run matched "MORIKO" to an unrelated project's URL
    (.../bollineni-nestor-by-bscpl-infrastructure-ltd-in-yelahanka) with
    zero relation to the searched name, and that silently slipped through.

    Requires at least ~40% of the project name's distinctive words (or 1,
    for very short/generic names) to appear in the URL slug. Not a perfect
    filter — two different projects can share a word — but it catches the
    "totally unrelated project" case, which is what DDG actually returned.
    """
    tokens = _name_tokens(name)
    if not tokens:
        return True  # nothing distinctive to check against — don't block
    slug = url.lower()
    hits = sum(1 for t in tokens if t in slug)
    threshold = max(1, -(-len(tokens) * 2 // 5))  # ceil(len*0.4)
    return hits >= threshold


def ddg_search(queries: list[str], validate_name: str | None = None) -> str | None:
    """
    Run DDG HTML queries in order; return the first Housing.com project URL found.
    Adds a polite 4s gap between queries for the same project.

    Uses GET with query params, not POST. Diagnosed directly: POST to this
    endpoint returns HTTP 202 with the generic DuckDuckGo homepage shell
    (no results at all), while GET with the same query returns a proper 200
    results page. GET is also how a browser actually submits this form.

    validate_name, when given, rejects a matched URL that doesn't plausibly
    relate to it (see _url_matches_name) and moves on to the next query
    instead of returning a mismatched project's page.
    """
    for attempt, query in enumerate(queries):
        try:
            resp = cf.get(
                "https://html.duckduckgo.com/html/",
                params={"q": query},
                headers=DDG_HEADERS,
                impersonate=IMPERSONATE,
                timeout=20,
            )
            if resp.status_code != 200:
                print(f"  DDG HTTP {resp.status_code}")
                body = (resp.text or "").strip().replace("\n", " ")
                print(f"  DDG body ({len(resp.text or '')} chars): {body[:300]!r}")
                time.sleep(10)
                continue

            urls = extract_ddg_result_url(resp.text)
            if urls:
                if validate_name and not _url_matches_name(urls, validate_name):
                    print(f"  matched URL doesn't look like '{validate_name}' "
                          f"— {urls} — trying next query")
                else:
                    return urls
            else:
                has_mention = "housing.com" in resp.text.lower()
                print(f"  DDG 200, {len(resp.text)} chars, "
                      f"{'mentions' if has_mention else 'no mention of'} "
                      f"housing.com in results")
                if has_mention:
                    diagnose_housing_mentions(resp.text)
                else:
                    print("    likely a genuine coverage gap for this project")

        except Exception as e:
            print(f"  DDG error (attempt {attempt + 1}): {e}")
            time.sleep(15)

        if attempt < len(queries) - 1:
            time.sleep(4)

    return None