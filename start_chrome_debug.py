"""start_chrome_debug.py — start YOUR normal Chrome with the CDP port bound.

The AI Studio voice automation attaches to your everyday Chrome (already
logged in, proven working) over the Chrome DevTools Protocol instead of
launching its own browser — Google blocks sign-in inside dedicated automation
profiles, but an attached tab reuses your real session and never sees a login
page. Attaching requires Chrome to be listening on the debug port
(config.AI_STUDIO_CDP_URL, default 127.0.0.1:9222).

Usage:
    python start_chrome_debug.py

Outcomes:
  - Port already bound: nothing to do, run the pipeline.
  - Chrome running WITHOUT the port: you'll be asked to close Chrome fully
    (all windows) and re-run this script — Chrome ignores the flag when
    another instance already owns the profile.
  - Chrome not running: starts it with the port + your last session restored.
"""
from __future__ import annotations

import subprocess
import sys
import urllib.request

import config

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def _port_bound(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/json/version", timeout=2):
            return True
    except Exception:
        return False


def _chrome_running() -> bool:
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq chrome.exe", "/NH"],
        capture_output=True, text=True,
    ).stdout
    return "chrome.exe" in out


def main() -> None:
    cdp_url = str(getattr(config, "AI_STUDIO_CDP_URL", "") or "http://127.0.0.1:9222").strip()
    port = cdp_url.rsplit(":", 1)[-1].strip("/")

    if _port_bound(cdp_url):
        print(f"Chrome is already listening on {cdp_url} — nothing to do. Run the pipeline.")
        return

    if _chrome_running():
        sys.exit(
            "Chrome is running but WITHOUT the debug port (it ignores the flag while another\n"
            "instance owns the profile). Close Chrome completely — every window — then run\n"
            "this script again."
        )

    chrome = next((p for p in CHROME_CANDIDATES if __import__("pathlib").Path(p).exists()), None)
    if not chrome:
        sys.exit("chrome.exe not found — install Google Chrome or edit CHROME_CANDIDATES.")

    print(f"Starting your Chrome with the debug port ({cdp_url}), restoring your last session...")
    subprocess.Popen([chrome, f"--remote-debugging-port={port}", "--restore-last-session"])
    print("Done. Once Chrome is up (and you're logged in as usual), run the pipeline.")


if __name__ == "__main__":
    main()
