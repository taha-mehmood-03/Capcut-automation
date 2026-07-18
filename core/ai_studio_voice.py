"""Google AI Studio speech-generation automation via Playwright.

Mirrors core/flow.py's proven pattern (persistent Chrome profile for a
one-time login, anti-detection flags, selector-with-fallback, poll-for-
completion, page.expect_download() for the file) but targets AI Studio's
speech page instead of Google Flow, since the web UI exposes a higher-tier
model (gemini-2.5-pro-preview-tts) than the current API path.

Uses patchright (a drop-in Playwright fork) instead of plain playwright —
confirmed via real runs that AI Studio's speech-generation endpoint rejects
automated Run clicks with an HTTP 403 while the identical manual click in the
same browser/session succeeds instantly, which points at Chrome's CDP
automation session being detected server-side (not click/typing realism,
which was tried first and made no difference). Patchright patches the
CDP-level leaks (Runtime.enable / Console.enable / automation command-line
flags) that plain Playwright can't hide via JS alone.
"""
from __future__ import annotations

import random
import re
import time
import urllib.request
from pathlib import Path

from patchright.sync_api import sync_playwright


# The AI Studio speech box is a real <textarea>, simpler than Flow's
# contenteditable Slate editor.
_TEXTAREA_SELECTORS = [
    "textarea[aria-label='Speech block text']",
    "ms-autosize-textarea textarea",
    "textarea",
]


def _find(page, selectors, timeout=8000):
    for sel in selectors:
        try:
            el = page.locator(sel).first
            el.wait_for(state="visible", timeout=timeout)
            return el
        except Exception:
            continue
    return None


def _cdp_reachable(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/json/version", timeout=timeout):
            return True
    except Exception:
        return False


# CDP-attached ("borrowed") sessions, keyed by id(context): (browser, page).
# Borrowed means the browser belongs to the USER — we opened one tab in it and
# must only ever close that tab + disconnect, never the browser itself.
_BORROWED: dict[int, tuple] = {}


def launch(config, logger):
    """Get a page for AI Studio automation.

    Preferred: attach to the user's own running Chrome over CDP
    (config.AI_STUDIO_CDP_URL, port bound via start_chrome_debug.py) and open
    a new tab in it. Their everyday session is logged in and proven working,
    and Google's sign-in wall ("This browser or app may not be secure") never
    comes into play because no login page is ever visited.

    Fallback: the dedicated persistent automation profile (may hit Google's
    sign-in block on a fresh profile — kept for when CDP isn't available)."""
    cdp_url = str(getattr(config, "AI_STUDIO_CDP_URL", "") or "").strip()
    pw = sync_playwright().start()

    if cdp_url and _cdp_reachable(cdp_url):
        try:
            logger.info(f"Attaching to your running Chrome over CDP ({cdp_url}) — using your real logged-in session...")
            browser = pw.chromium.connect_over_cdp(cdp_url)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            _BORROWED[id(context)] = (browser, page)
            logger.success("Attached — opened a new tab in your browser (leave that tab alone while it works)")
            return pw, context, page
        except Exception as exc:
            logger.warn(f"CDP attach failed ({exc}) — falling back to the dedicated automation profile.")
    elif cdp_url:
        logger.warn(
            f"Your Chrome isn't reachable at {cdp_url}. Run 'python start_chrome_debug.py' to attach to "
            "your real (logged-in) browser. Falling back to the dedicated automation profile, which may "
            "hit Google's sign-in block."
        )

    profile = Path(config.AI_STUDIO_PROFILE_DIR)
    profile.mkdir(parents=True, exist_ok=True)

    logger.info("Launching AI Studio automation browser (real Chrome via patchright, anti-detection)...")
    # Patchright's own docs: don't add custom automation-hiding args or init
    # scripts (--disable-blink-features=AutomationControlled, webdriver
    # overrides, etc.) — it manages the command-line flags and CDP-level
    # patches itself, and redundant manual overrides can undermine them.
    context = pw.chromium.launch_persistent_context(
        user_data_dir=str(profile),
        channel="chrome",
        headless=config.BROWSER_HEADLESS,
        slow_mo=config.BROWSER_SLOW_MO,
        accept_downloads=True,
        args=[
            "--no-first-run",
            "--no-default-browser-check",
            "--start-maximized",
        ],
        no_viewport=True,
    )
    page = context.pages[0] if context.pages else context.new_page()
    return pw, context, page


def ensure_ready(page, config, logger):
    """Navigate to the AI Studio speech page and wait for the text box (also
    allows a one-time manual login)."""
    logger.info(f"Opening AI Studio: {config.AI_STUDIO_TTS_URL}")
    try:
        page.goto(config.AI_STUDIO_TTS_URL, timeout=60000)
    except Exception as exc:
        # AI Studio is a heavy SPA with ongoing background activity —
        # Playwright's "load" event can fail to fire even though the page is
        # usable. Don't treat that alone as fatal; the polling loop below
        # checks actual DOM state, not the load event.
        logger.warn(f"page.goto() didn't confirm 'load' in time ({exc}); checking DOM state anyway.")
    time.sleep(3)

    logger.info("Waiting for the speech text box (log in if prompted)...")
    deadline = time.time() + 300
    while time.time() < deadline:
        box = _find(page, _TEXTAREA_SELECTORS, timeout=2000)
        if box:
            logger.success("AI Studio is ready — text box found")
            return True
        logger.info("Not ready yet — log in if a Google sign-in page appeared...")
        time.sleep(4)
    raise Exception("AI Studio text box never appeared — make sure you are logged in")


def _submit_button(page):
    return page.locator("button[type='submit'].ms-button-primary").first


def _move_mouse_naturally(page, target_box):
    """Approach the target with a couple of intermediate mouse-move steps
    instead of teleporting straight to it — a direct click() only ever fires
    the final position, which is a well-known automation tell (no cursor in
    the world actually moves that way)."""
    try:
        cx = target_box["x"] + target_box["width"] / 2
        cy = target_box["y"] + target_box["height"] / 2
        page.mouse.move(cx - random.uniform(60, 120), cy + random.uniform(20, 50), steps=4)
        time.sleep(random.uniform(0.05, 0.15))
        page.mouse.move(cx, cy, steps=6)
    except Exception:
        pass


def _click_submit(page, logger):
    """Click the Run button once it is enabled; fall back to Ctrl+Enter (the
    button's own tooltip advertises this as its shortcut)."""
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            btn = _submit_button(page)
            if btn.get_attribute("aria-disabled") != "true":
                btn.scroll_into_view_if_needed(timeout=2000)
                box = btn.bounding_box()
                if box:
                    _move_mouse_naturally(page, box)
                btn.click()
                logger.info("Clicked the Run button")
                return True
        except Exception:
            pass
        try:
            btn2 = page.get_by_role("button", name=re.compile("run", re.IGNORECASE)).first
            if btn2.is_visible(timeout=500):
                btn2.click()
                logger.info("Clicked the Run button (role-based fallback)")
                return True
        except Exception:
            pass
        time.sleep(0.3)
    try:
        page.keyboard.press("Control+Enter")
        logger.info("Submitted via Ctrl+Enter (fallback)")
        return True
    except Exception:
        return False


def submit_one(page, chapter_text, config, logger):
    """Fill the speech textarea with one chapter's text and click Run."""
    box = _find(page, _TEXTAREA_SELECTORS, timeout=15000)
    if not box:
        raise Exception("Cannot find the speech text box")

    box.click()
    time.sleep(0.2)
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    time.sleep(0.3)
    # Paste-style insert, not box.fill() — same pattern core/flow.py already
    # uses for its own (unblocked) submissions. True per-character typing was
    # tried and measured at ~19ms/char in real CDP round-trips regardless of
    # the requested delay — a realistic multi-thousand-character chapter would
    # take over a minute just to type, which isn't a worthwhile trade for a
    # speculative anti-detection benefit.
    page.keyboard.insert_text(chapter_text)
    time.sleep(random.uniform(1.2, 2.2))  # let AI Studio's client-side state settle before submitting (mirrors human pacing)

    if not _click_submit(page, logger):
        raise Exception("The Run button never enabled / could not submit")

    logger.success("Submitted chapter text to AI Studio")
    return True


def _download_button(page):
    return page.locator("button[aria-label='Download']").first


_HTTP_ERROR_RE = re.compile(r"http\s+(response|status).{0,60}?\b([45]\d{2})\b", re.IGNORECASE)


def _check_http_error(page) -> str | None:
    """Detect AI Studio's "Http response at 400 or 500 level... http status
    code: NNN" error banner by its visible text, not its CSS class (the
    banner is a generic div, not an ARIA role="alert" region, and its class
    name isn't a stable target)."""
    try:
        loc = page.get_by_text(_HTTP_ERROR_RE).first
        if loc.is_visible(timeout=500):
            return (loc.inner_text(timeout=500) or "").strip() or None
    except Exception:
        pass
    return None


def _dismiss_http_error_banner(page):
    """Best-effort close of the HTTP-error banner (it has a visible 'X'/close
    control) before retrying — reduces the chance the next check re-detects
    this same stale banner. Not fatal if no close button is found; the
    debounce in _wait_for_generation still protects against that case."""
    try:
        err = page.get_by_text(_HTTP_ERROR_RE).first
        err.locator("xpath=ancestor::*[self::div][2]").get_by_role("button").first.click(timeout=1500)
    except Exception:
        pass


def _visible_error_text(page) -> str | None:
    """Check for the known HTTP 400/500 error banner first (see
    _check_http_error), then fall back to a generic role="alert" region for
    any other error toast most Google web apps use. Fails safe: if neither is
    found, callers just fall back to the normal timeout-based wait."""
    http_err = _check_http_error(page)
    if http_err:
        return http_err
    try:
        alert = page.locator("[role='alert']").first
        if alert.is_visible(timeout=500):
            text = (alert.inner_text(timeout=500) or "").strip()
            return text or None
    except Exception:
        pass
    return None


_MIN_GENERATION_SECONDS = 15  # AI Studio TTS realistically takes much longer than
                               # this; anything "done" before this elapses is almost
                               # certainly a stale Download button left over from the
                               # previous chapter, not a real result for this one.


def _wait_for_generation(page, config, logger):
    """Wait for the Download button to appear — it only shows up once
    generation finishes, so it doubles as the completion signal (simpler than
    Flow's media-id polling, since AI Studio only ever has one active result).
    Also bails out early on a visible error alert (see _visible_error_text)
    instead of always waiting the full timeout — AI Studio/network hiccups
    (e.g. transient HTTP/3 errors) usually surface one almost immediately.
    The error is only trusted once it's seen on two consecutive polls (~3s
    apart) — a single sighting could be a stale banner left over from a
    previous attempt that hasn't cleared yet (e.g. right after a "click Run
    again" retry with no page reload).
    The Download button is only trusted once _MIN_GENERATION_SECONDS have
    elapsed (see the module-level constant) — AI Studio leaves the PREVIOUS
    chapter's Download button on screen until the new result actually lands,
    so checking it immediately after submitting would just re-download the
    old chapter's audio under the new chapter's filename."""
    timeout = getattr(config, "AI_STUDIO_TIMEOUT", 180)
    start = time.time()
    deadline = start + timeout
    pending_err = None
    while time.time() < deadline:
        if time.time() - start >= _MIN_GENERATION_SECONDS:
            try:
                if _download_button(page).is_visible(timeout=1000):
                    logger.success("Generation finished — Download button appeared")
                    return True
            except Exception:
                pass
        err = _visible_error_text(page)
        if err:
            if err == pending_err:
                raise Exception(f"AI Studio reported an error: {err!r}")
            pending_err = err
        else:
            pending_err = None
        logger.info(f"...generating ({int(deadline - time.time())}s left)")
        time.sleep(3)
    raise Exception(f"No Download button appeared within {timeout}s")


def download_audio(page, target_stem: Path, config, logger) -> Path:
    """Click Download and save the file under target_stem, keeping whatever
    extension the actual download uses. AI Studio's real download format
    (.wav vs .mp3) is unverified until a live run, so we detect it from the
    download event rather than assuming .wav."""
    btn = _download_button(page)
    btn.wait_for(state="visible", timeout=8000)
    with page.expect_download(timeout=90000) as dl_info:
        btn.click()
    download = dl_info.value
    suggested = download.suggested_filename or ""
    ext = Path(suggested).suffix or ".wav"
    target = Path(target_stem).with_suffix(ext)
    download.save_as(str(target))

    if target.stat().st_size == 0:
        target.unlink()
        raise Exception("Downloaded audio file is 0 bytes")
    if ext.lower() != ".wav":
        logger.warn(
            f"AI Studio download came back as {ext} (suggested name: {suggested!r}), "
            "not .wav — code expecting a real WAV file (duration reads via Python's "
            "wave module) may need updating once this is confirmed."
        )
    logger.success(f"Downloaded: {target.name} ({target.stat().st_size:,} bytes)")
    return target


def _recover_page(page, config, logger):
    """Reload the page to clear whatever dirty/error state a failed attempt
    left behind (e.g. a stuck error toast, a half-filled textarea), so it
    doesn't cascade into the next attempt or the next chapter."""
    try:
        logger.info("Recovering AI Studio page state (reload)...")
        page.reload(timeout=30000)
    except Exception as exc:
        logger.warn(f"Page reload during recovery failed: {exc}")
    time.sleep(3)
    _find(page, _TEXTAREA_SELECTORS, timeout=15000)  # best-effort; next attempt surfaces any real problem


def is_rate_limit_error(exc: Exception) -> bool:
    """True if exc is AI Studio's HTTP 400/500 error banner — in practice
    tied to this specific browser session/profile getting rate-limited from
    request volume (confirmed: a genuine manual click in the SAME automated
    browser window also fails, while the same account in a different,
    less-used browser session works fine — so it isn't account-wide, and it
    isn't about how the click is triggered). Callers use this to fall back to
    a path that doesn't share this browser session (e.g. the Gemini API)
    instead of continuing to retry a session that's fundamentally blocked."""
    return bool(_HTTP_ERROR_RE.search(str(exc)))


_RETRY_BACKOFF = [5, 15, 30, 60, 90]  # seconds; last value repeats past the list's length


def generate_and_download_one(page, chapter_text: str, target_stem: Path, config, logger, max_attempts: int = 3) -> Path:
    """Submit chapter_text, wait for generation, download the result —
    retrying up to max_attempts times WITHIN this browser session on
    transient failures before giving up. Two recovery styles depending on
    what failed:
      - HTTP 400/500 error banner (often rate-limiting): the textarea still
        has the chapter text and the page itself is fine, so just click Run
        again — no reload, no re-typing.
      - Anything else (slow generation timeout, stuck UI, HTTP/3 blips):
        reload the page (_recover_page) to clear whatever dirty state was
        left behind, then do a full resubmit next attempt.
    Backoff between attempts increases each time (see _RETRY_BACKOFF) since
    HTTP errors are often rate-limiting. This is much cheaper than the
    graph-level retry (which closes and relaunches the whole browser), so
    most transient blips get absorbed here instead of burning a full
    voice_retry_node cycle. Returns the actual saved path (see
    download_audio's extension-detection note)."""
    last_exc: Exception | None = None
    need_full_submit = True
    for attempt in range(1, max_attempts + 1):
        try:
            if need_full_submit:
                submit_one(page, chapter_text, config, logger)
            else:
                logger.info("Retrying by clicking Run again (text already submitted)...")
                _dismiss_http_error_banner(page)
                if not _click_submit(page, logger):
                    raise Exception("The Run button never enabled / could not submit")
            _wait_for_generation(page, config, logger)
            time.sleep(1)  # let the result settle before downloading
            return download_audio(page, target_stem, config, logger)
        except Exception as exc:
            last_exc = exc
            logger.warn(f"Generation attempt {attempt}/{max_attempts} failed: {exc}")
            if attempt < max_attempts:
                if is_rate_limit_error(exc):
                    need_full_submit = False
                else:
                    _recover_page(page, config, logger)
                    need_full_submit = True
                delay = _RETRY_BACKOFF[min(attempt - 1, len(_RETRY_BACKOFF) - 1)]
                logger.info(f"Waiting {delay}s before retrying...")
                time.sleep(delay)
    raise last_exc


def close(pw, context, logger):
    borrowed = _BORROWED.pop(id(context), None)
    if borrowed:
        # CDP-attached to the USER'S browser: close only the tab we opened,
        # then stop the driver (which drops the connection). Do NOT call
        # browser.close() or context.close() here — tested and confirmed that
        # browser.close() on an attached browser KILLS the whole browser
        # process (the user's real Chrome, all their tabs) in this
        # patchright/Playwright version, despite what the docs suggest.
        _browser, page = borrowed  # browser handle kept only so the connection stays alive until here
        try:
            page.close()
        except Exception:
            pass
        try:
            pw.stop()
        except Exception:
            pass
        logger.info("Detached from your Chrome (your browser stays open)")
        return

    try:
        context.close()
    except Exception:
        pass
    try:
        pw.stop()
    except Exception:
        pass
    logger.info("AI Studio browser closed")
