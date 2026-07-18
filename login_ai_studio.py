"""login_ai_studio.py — one-time manual Google login for the AI Studio automation profile.

Google blocks sign-in inside automation-driven browsers ("This browser or app
may not be secure"), even with anti-detection patches. The reliable pattern:
log in ONCE in plain Chrome (zero automation attached) pointed at the SAME
profile directory the automation uses. The session cookies persist in the
profile, so the automated runs start already logged in and never hit the
sign-in page at all.

Usage:
    python login_ai_studio.py

Then: sign in to Google in the Chrome window that opens, wait until the
AI Studio speech page loads fully, and close the window. Done — run the
pipeline normally afterwards.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import config

CHROME_CANDIDATES = [
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
]


def main() -> None:
    chrome = next((p for p in CHROME_CANDIDATES if p.exists()), None)
    if not chrome:
        sys.exit("chrome.exe not found — install Google Chrome or edit CHROME_CANDIDATES.")

    profile = Path(config.AI_STUDIO_PROFILE_DIR)
    profile.mkdir(parents=True, exist_ok=True)

    print(f"Opening plain Chrome with profile: {profile}")
    print("1. Sign in to your Google account in the window that opens.")
    print("2. Wait until the AI Studio speech page fully loads.")
    print("3. Close the Chrome window. Then run the pipeline normally.")
    subprocess.Popen([
        str(chrome),
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        config.AI_STUDIO_TTS_URL,
    ])


if __name__ == "__main__":
    main()
