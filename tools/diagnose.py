"""
Standalone network diagnostic — run this alone before the full scraper.

Tests the two external dependencies in isolation:
  1. DuckDuckGo HTML endpoint (project URL discovery, via curl_cffi)
  2. Housing.com direct fetch (via Camoufox — curl_cffi's TLS impersonation
     alone stopped clearing Housing.com's Akamai JS-sensor challenge; see
     scraper/fetch.py for details)

Prints full response details (status, headers, body snippet) for both,
so a non-200 / unexpected response can be diagnosed precisely instead
of guessed at.

Usage:
    pip install curl_cffi camoufox[geoip]
    python -m camoufox fetch
    python tools/diagnose.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from curl_cffi import requests as cf
    import curl_cffi
except ImportError:
    print("ERROR: curl_cffi not installed. Run: pip install curl_cffi")
    sys.exit(1)

IMPERSONATE = "chrome146"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
DDG_HEADERS = {
    **HEADERS,
    "Accept": "text/html,*/*",
    "Content-Type": "application/x-www-form-urlencoded",
}


def show(label: str, resp) -> None:
    print(f"\n--- {label} ---")
    print(f"Status      : {resp.status_code}")
    print(f"Final URL   : {resp.url}")
    print(f"Headers     :")
    for k, v in resp.headers.items():
        print(f"    {k}: {v}")
    body = resp.text or ""
    print(f"Body length : {len(body)} chars")
    snippet = body.strip().replace("\n", " ")[:500]
    print(f"Body snippet: {snippet!r}")

    lower = body.lower()
    flags = []
    if "captcha" in lower:
        flags.append("contains 'captcha'")
    if "unusual traffic" in lower or "automated" in lower:
        flags.append("mentions automated/unusual traffic")
    if "rate limit" in lower or "too many requests" in lower:
        flags.append("mentions rate limiting")
    if len(body) < 200:
        flags.append("suspiciously short body — likely a block/holding page, not real results")
    if flags:
        print(f"Flags       : {'; '.join(flags)}")


def test_ddg():
    print("\n" + "=" * 60)
    print("TEST 1: DuckDuckGo HTML endpoint (POST)")
    print("=" * 60)
    try:
        resp = cf.post(
            "https://html.duckduckgo.com/html/",
            data={"q": "Kalpataru Vista Pune housing.com"},
            headers=DDG_HEADERS,
            impersonate=IMPERSONATE,
            timeout=20,
        )
        show("POST html.duckduckgo.com/html/", resp)
    except Exception as e:
        print(f"POST request raised an exception: {e!r}")

    # Also try GET, in case POST specifically is what's triggering a
    # different code path on DDG's side.
    print("\n" + "-" * 60)
    print("TEST 1b: Same query via GET instead of POST")
    print("-" * 60)
    try:
        resp = cf.get(
            "https://html.duckduckgo.com/html/",
            params={"q": "Kalpataru Vista Pune housing.com"},
            headers=HEADERS,
            impersonate=IMPERSONATE,
            timeout=20,
        )
        show("GET html.duckduckgo.com/html/", resp)
    except Exception as e:
        print(f"GET request raised an exception: {e!r}")


def test_housing():
    print("\n" + "=" * 60)
    print("TEST 2: Housing.com direct fetch (Camoufox stealth browser)")
    print("=" * 60)
    try:
        from scraper.fetch import fetch_page, close_camoufox_browser
    except ImportError as e:
        print(f"ERROR: camoufox not installed/importable: {e!r}")
        print("Run: pip install camoufox[geoip]  &&  python -m camoufox fetch")
        return
    # A known real project page — a generic landing-page URL like
    # /in/buy/flats-for-sale-in-nagpur can 404 independently of bot
    # detection, which muddies the diagnosis.
    url = "https://housing.com/buy-green-space-city-3-by-green-space-infra-in-jamtha-nagpur-maharashtra-pid-50811"
    try:
        html = fetch_page(url)
        if html:
            print(f"Status      : 200 (via Camoufox)")
            print(f"Body length : {len(html)} chars")
            snippet = html.strip().replace("\n", " ")[:500]
            print(f"Body snippet: {snippet!r}")
            if "security alert" in html.lower():
                print("Flags       : still hit Akamai's Security Alert page")
        else:
            print("fetch_page returned None — see HTTP/error lines printed above")
    finally:
        close_camoufox_browser()


def main():
    print(f"curl_cffi version: {curl_cffi.__version__}")
    test_ddg()
    test_housing()
    print("\n" + "=" * 60)
    print("Done. Paste this full output back for diagnosis.")
    print("=" * 60)


if __name__ == "__main__":
    main()
