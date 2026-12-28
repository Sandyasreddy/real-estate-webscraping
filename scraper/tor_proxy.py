"""
Tor process management + identity rotation for the Housing.com scraper.

Launches a local Tor instance (bundled tor.exe under tor_bundle/tor/) with a
SOCKS proxy on 127.0.0.1:9050 and a control port on 9051, and exposes
rotate_identity() to request a new circuit (new exit IP) via the control
port's NEWNYM signal.
"""

import atexit
import os
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
TOR_EXE = os.path.join(_ROOT, "tor_bundle", "tor", "tor.exe")
DATA_DIR = os.path.join(_ROOT, "tor_bundle", "data")
SOCKS_PORT = 9050
CONTROL_PORT = 9051

_tor_process = None
_controller = None


def is_enabled() -> bool:
    return os.environ.get("SCRAPER_USE_TOR") == "1"


def socks_proxy_url() -> str:
    return f"socks5h://127.0.0.1:{SOCKS_PORT}"


def start_tor(timeout=None):
    """Launch tor.exe (if not already running) and connect the controller.
    Safe to call repeatedly — a no-op once already started."""
    global _tor_process, _controller
    if _tor_process is not None:
        return

    import stem.process
    from stem.control import Controller

    os.makedirs(DATA_DIR, exist_ok=True)
    print("  [tor] launching tor.exe, waiting for bootstrap (can take ~30-60s)...")
    _tor_process = stem.process.launch_tor_with_config(
        tor_cmd=TOR_EXE,
        config={
            "SocksPort": str(SOCKS_PORT),
            "ControlPort": str(CONTROL_PORT),
            "DataDirectory": DATA_DIR,
            "CookieAuthentication": "1",
        },
        take_ownership=True,
        timeout=timeout,
    )
    _controller = Controller.from_port(port=CONTROL_PORT)
    _controller.authenticate()
    print(f"  [tor] bootstrapped — SOCKS proxy on 127.0.0.1:{SOCKS_PORT}")
    atexit.register(stop_tor)


def rotate_identity():
    """Request a new Tor circuit (new exit IP). Respects Tor's own
    rate limit on how often NEWNYM can actually take effect."""
    global _controller
    if _controller is None:
        return
    from stem import Signal
    wait = _controller.get_newnym_wait()
    if wait > 0:
        time.sleep(wait)
    _controller.signal(Signal.NEWNYM)
    print("  [tor] rotated identity — new circuit requested")
    time.sleep(5)  # give the new circuit a moment to build


def stop_tor():
    global _tor_process, _controller
    if _controller is not None:
        try:
            _controller.close()
        except Exception:
            pass
        _controller = None
    if _tor_process is not None:
        try:
            _tor_process.kill()
        except Exception:
            pass
        _tor_process = None
