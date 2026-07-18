"""Log a Flow browser profile into a (different) Google account.

Each entry in config.FLOW_PROFILE_DIRS must be signed into its OWN Google
account — that's what makes credit rotation useful. If a profile was copied
from the main one, it carries the same account's cookies; use --reset to wipe
it and sign in fresh.

Usage:
    python login_flow_profile.py 2            # open browser_profile_2 on Flow
    python login_flow_profile.py 2 --reset    # wipe it first, then sign in fresh
    python login_flow_profile.py              # list profiles + current state

The browser stays open until you press Enter in this terminal — sign in to the
Google account you want this profile to use, open Flow, then come back and
press Enter. Uses the exact same launch fingerprint as the agent (real Chrome,
anti-automation flags), so the login survives for automation runs.
"""
import shutil
import sys
import time
from pathlib import Path

import config
from core import flow


class PrintLogger:
    def info(self, m): print(f"[info] {m}", flush=True)
    def warn(self, m): print(f"[warn] {m}", flush=True)
    def error(self, m): print(f"[error] {m}", flush=True)
    def success(self, m): print(f"[ok] {m}", flush=True)


def main():
    logger = PrintLogger()
    profiles = flow.profile_dirs(config)

    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    reset = "--reset" in sys.argv[1:]

    if not args:
        print("Flow browser profiles (config.FLOW_PROFILE_DIRS):")
        for i, p in enumerate(profiles, 1):
            state = "exists" if Path(p).exists() and any(Path(p).iterdir()) else "empty/new"
            print(f"  {i}. {p}  [{state}]")
        print(f"\nRun: python {Path(__file__).name} <number> [--reset]")
        return

    idx = int(args[0])
    if not (1 <= idx <= len(profiles)):
        raise SystemExit(f"Profile number must be 1..{len(profiles)}")
    profile = Path(profiles[idx - 1])

    if reset and profile.exists():
        print(f"Wiping profile: {profile}")
        shutil.rmtree(profile)

    pw, ctx, page = flow.launch(config, logger, profile_dir=profile)
    try:
        try:
            page.goto(config.GOOGLE_FLOW_URL, timeout=60000)
        except Exception:
            pass  # heavy SPA — the page is usually usable anyway
        time.sleep(2)
        print()
        print("=" * 62)
        print(f"Profile: {profile.name}")
        print("1. Sign OUT of the current Google account if one is signed in")
        print("   (avatar top-right -> Sign out), or use --reset next time.")
        print("2. Sign IN with the account this profile should use.")
        print("3. Make sure Flow loads and you can open/create a project.")
        print("4. When done, simply CLOSE the browser window to save.")
        print("=" * 62, flush=True)
        # Wait until the user closes the browser window. page.title() does a
        # real roundtrip, so it both pumps Playwright events and raises once
        # the browser is gone.
        while True:
            try:
                pages = ctx.pages
                if not pages:
                    break
                pages[0].title()
            except Exception:
                break
            time.sleep(2)
    finally:
        flow.close(pw, ctx, logger)
    logger.success(f"Profile '{profile.name}' saved.")


if __name__ == "__main__":
    main()
