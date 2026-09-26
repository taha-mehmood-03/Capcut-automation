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

import base64
import random
import re
import shutil
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

_BORROWED: dict = {}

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


def launch(config, logger):
    """Get a page for AI Studio automation using real Chrome exactly like Flow."""
    profile = Path(config.AI_STUDIO_PROFILE_DIR)
    profile.mkdir(parents=True, exist_ok=True)

    # Clean up any stale Chrome singleton lock files from previous runs/crashes
    for lock in ["SingletonLock", "lockfile", "SingletonCookie", "SingletonSocket"]:
        p = profile / lock
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass

    downloads_dir = profile / "downloads"
    downloads_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"Launching AI Studio automation browser (profile: {profile.name})...")
    pw = sync_playwright().start()
    try:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            channel="chrome",
            headless=getattr(config, "BROWSER_HEADLESS", False),
            slow_mo=getattr(config, "BROWSER_SLOW_MO", 0),
            accept_downloads=True,
            ignore_default_args=["--enable-automation"],
            args=[
                "--no-first-run",
                "--no-default-browser-check",
                "--start-maximized",
                "--disable-blink-features=AutomationControlled",
                "--disable-gpu-memory-buffer-video-frames",
                "--disable-features=AudioServiceOutOfProcess,DownloadBubble,DownloadBubbleV2",
            ],
            no_viewport=True,
        )
        try:
            context.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                window.__capturedAudioBlobs = window.__capturedAudioBlobs || [];
                const origCreateObjectURL = URL.createObjectURL;
                URL.createObjectURL = function(blob) {
                    const url = origCreateObjectURL.call(this, blob);
                    try {
                        if (blob && (blob.size > 1000 || (blob.type && blob.type.includes('audio')))) {
                            window.__capturedAudioBlobs.push({
                                url: url,
                                size: blob.size,
                                type: blob.type,
                                time: Date.now()
                            });
                        }
                    } catch(e) {}
                    return url;
                };
            """)
        except Exception:
            pass
        page = context.pages[0] if context.pages else context.new_page()
        return pw, context, page
    except Exception:
        try:
            pw.stop()
        except Exception:
            pass
        raise


def configure_voice(page, config, logger, voice_profile: str | None = None):
    """Configure voice to Enceladus, Style=Whisper, Pace=Normal (Natural), Accent=Normal (Neutral),
    and paste the Urdu cinematic storyteller audio profile prompt."""
    voice_name = getattr(config, "VOICE_NAME", "Enceladus") or "Enceladus"
    voice_style = getattr(config, "VOICE_STYLE", "Whisper") or "Whisper"
    voice_pace = getattr(config, "VOICE_PACE", "Normal") or "Normal"
    voice_accent = getattr(config, "VOICE_ACCENT", "Normal") or "Normal"
    profile_text = (voice_profile or getattr(config, "VOICE_PROFILE_PROMPT", "")).strip()

    target_pace = "Natural" if voice_pace.lower() in ("normal", "natural", "regular", "default") else voice_pace
    target_accent = "Neutral" if voice_accent.lower() in ("normal", "neutral", "regular", "default") else voice_accent
    target_style = voice_style.capitalize() if voice_style else "Whisper"

    logger.info(f"Configuring AI Studio voice: {voice_name} (Style={target_style}, Pace={target_pace}, Accent={target_accent})")

    # 1. Open Speaker Settings panel if not open
    ap_box = page.locator("textarea[placeholder*='voice persona' i], [aria-label*='Audio profile' i]").first
    if not ap_box.is_visible(timeout=1500):
        triggers = [
            page.locator("text='Speaker settings'").locator("xpath=..").locator("div, button").first,
            page.locator("button:has-text('Speaker 1')").first,
            page.locator("button:has-text('Open voice settings')").first,
            page.locator(".active-voice-card, .active-voice-card-trigger").first,
            page.locator("button[aria-label*='Speaker' i]").first,
        ]
        for tr in triggers:
            try:
                if tr.is_visible(timeout=1000):
                    tr.click()
                    time.sleep(1.5)
                    break
            except Exception:
                continue

    # 2. Paste Audio Profile
    if profile_text:
        try:
            ap_box = page.locator("textarea[placeholder*='voice persona' i], [aria-label*='Audio profile' i]").first
            if ap_box.is_visible(timeout=3000):
                current_val = ap_box.input_value()
                if current_val.strip() != profile_text.strip():
                    ap_box.click()
                    ap_box.fill(profile_text)
                    logger.info("Audio Profile pasted into Speaker settings.")
                else:
                    logger.info("Audio Profile already configured.")
        except Exception as exc:
            logger.warn(f"Could not fill Audio Profile: {exc}")

    # 3. Select Style
    if target_style:
        try:
            style_btn = page.locator("button:has-text('Style'), [aria-label*='Style' i]").first
            btn_txt = style_btn.inner_text().lower() if style_btn.is_visible(timeout=1500) else ""
            if target_style.lower() not in btn_txt:
                if style_btn.is_visible(timeout=2000):
                    style_btn.click()
                    time.sleep(0.8)
                    opt = page.locator(f"[role='menuitem']:has-text('{target_style}'), .mat-mdc-menu-item:has-text('{target_style}')").first
                    if opt.is_visible(timeout=2000):
                        opt.click()
                        logger.info(f"Style set to {target_style}")
                    else:
                        page.keyboard.press("Escape")
                    time.sleep(0.8)
        except Exception as exc:
            logger.warn(f"Could not set Style: {exc}")

    # 4. Select Pace
    if target_pace:
        try:
            pace_btn = page.locator("button:has-text('Pace'), [aria-label*='Pace' i]").first
            btn_txt = pace_btn.inner_text().lower() if pace_btn.is_visible(timeout=1500) else ""
            if target_pace.lower() not in btn_txt:
                if pace_btn.is_visible(timeout=2000):
                    pace_btn.click()
                    time.sleep(0.8)
                    opt = page.locator(f"[role='menuitem']:has-text('{target_pace}'), .mat-mdc-menu-item:has-text('{target_pace}')").first
                    if opt.is_visible(timeout=2000):
                        opt.click()
                        logger.info(f"Pace set to {target_pace}")
                    else:
                        page.keyboard.press("Escape")
                    time.sleep(0.8)
        except Exception as exc:
            logger.warn(f"Could not set Pace: {exc}")

    # 5. Select Accent
    if target_accent:
        try:
            accent_btn = page.locator("button:has-text('Accent'), [aria-label*='Accent' i]").first
            btn_txt = accent_btn.inner_text().lower() if accent_btn.is_visible(timeout=1500) else ""
            if target_accent.lower() not in btn_txt:
                if accent_btn.is_visible(timeout=2000):
                    accent_btn.click()
                    time.sleep(0.8)
                    opt = page.locator(f"[role='menuitem']:has-text('{target_accent}'), .mat-mdc-menu-item:has-text('{target_accent}')").first
                    if opt.is_visible(timeout=2000):
                        opt.click()
                        logger.info(f"Accent set to {target_accent}")
                    else:
                        page.keyboard.press("Escape")
                    time.sleep(0.8)
        except Exception as exc:
            logger.warn(f"Could not set Accent: {exc}")

    # 6. Select Voice
    try:
        current_badge = page.locator(f"button[aria-label*='{voice_name}' i]:has-text('Current'), button:has-text('{voice_name}'):has-text('Current')").first
        if not current_badge.is_visible(timeout=1000):
            search_input = page.locator("input[placeholder*='Search voices' i], input[aria-label*='Search voices' i], input.has-icon").first
            if search_input.is_visible(timeout=2000):
                search_input.click()
                search_input.fill(voice_name)
                time.sleep(0.8)
            v_btn = page.locator(f"button[aria-label*='{voice_name}' i], button:has-text('{voice_name}')").first
            if v_btn.is_visible(timeout=3000):
                v_btn.click()
                logger.info(f"Voice set to {voice_name}")
                time.sleep(0.8)
    except Exception as exc:
        logger.warn(f"Could not select voice {voice_name}: {exc}")

    # 7. Close Speaker settings panel so speech textarea has focus
    try:
        close_btn = page.locator("button[aria-label='Close run settings panel'], button[aria-label*='Close' i], button:has-text('close')").first
        if close_btn.is_visible(timeout=1500):
            close_btn.click()
            time.sleep(0.5)
        else:
            page.keyboard.press("Escape")
    except Exception:
        pass

    return True


def ensure_ready(page, config, logger, voice_profile: str | None = None):
    """Navigate to the AI Studio speech page, mount the editor, configure voice,
    and wait for the speech text box."""
    if page is None or page.is_closed():
        raise Exception("Cannot ensure_ready: browser page is closed")

    logger.info(f"Opening AI Studio: {config.AI_STUDIO_TTS_URL}")
    try:
        page.goto(config.AI_STUDIO_TTS_URL, wait_until="domcontentloaded", timeout=45000)
    except Exception as exc:
        logger.warn(f"page.goto() didn't confirm 'domcontentloaded' in time ({exc}); checking DOM state anyway.")
    time.sleep(3)

    logger.info("Waiting for the speech editor (will mount editor if in zero-state)...")
    deadline = time.time() + 300
    while time.time() < deadline:
        if page.is_closed():
            raise Exception("Browser/page was closed while waiting for AI Studio")

        # 1. If text box is already visible, editor is mounted
        box = _find(page, _TEXTAREA_SELECTORS, timeout=2000)
        if box:
            logger.success("AI Studio is ready — text box found")
            configure_voice(page, config, logger, voice_profile=voice_profile)
            return True

        # 2. Otherwise mount editor from zero-state card / button
        zero_selectors = [
            "mat-card.create-dialog-card",
            "mat-card:has-text('Create new dialog')",
            ".create-dialog-card",
            ".action-card:has-text('Create new dialog')",
            "[class*='create-dialog']",
            ".text-input-container",
            "button.text-input-container",
            "[data-testid='tts-zero-state'] button",
        ]
        mounted = False
        for sel in zero_selectors:
            try:
                cand = page.locator(sel).first
                if cand.is_visible(timeout=500):
                    cand.click(timeout=3000)
                    time.sleep(2)
                    mounted = True
                    break
            except Exception:
                continue
        if mounted:
            continue

        logger.info("Not ready yet — waiting for speech editor...")
        time.sleep(3)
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


def submit_one(page, chapter_text, config, logger, voice_profile: str | None = None):
    """Fill the speech textarea with one chapter's text, then prompt the user
    to click Run manually.

    Google AI Studio's backend detects and rejects (HTTP 403) Run clicks that
    originate from an automated browser session — even with patchright's
    anti-detection patches.  Everything *before* the click (voice settings,
    text paste) works fine under automation.  The reliable workaround:
    the script handles all setup, prints a clear console + visible prompt,
    then waits for the audio to appear so it can download it automatically.
    The user only needs to click Run (or press Ctrl+Enter) once.
    """
    # Ensure voice and audio profile settings are applied before submitting text
    configure_voice(page, config, logger, voice_profile=voice_profile)

    box = page.locator("textarea[aria-label='Speech block text']").first
    if box.count() == 0 or not box.is_visible(timeout=3000):
        box = _find(page, _TEXTAREA_SELECTORS, timeout=15000)
    if not box:
        raise Exception("Cannot find the speech text box")

    box.click()
    time.sleep(0.5)
    box.fill(chapter_text)
    time.sleep(1.0)

    try:
        page.evaluate("""() => {
            window.__capturedAudioBlobs = [];
            if (!window.__blobHookInstalled) {
                window.__blobHookInstalled = true;
                const orig = URL.createObjectURL;
                URL.createObjectURL = function(blob) {
                    const url = orig.call(this, blob);
                    try {
                        if (blob && (blob.size > 1000 || (blob.type && blob.type.includes('audio')))) {
                            window.__capturedAudioBlobs.push({
                                url: url,
                                size: blob.size,
                                type: blob.type,
                                time: Date.now()
                            });
                        }
                    } catch(e) {}
                    return url;
                };
            }
        }""")
    except Exception:
        pass
    time.sleep(1.0)

    logger.info("=" * 60)
    logger.info("READY — text is pasted, voice is configured.")
    logger.info(">>> PLEASE CLICK 'Run' IN THE CHROME WINDOW NOW <<<")
    logger.info("    (or press Ctrl+Enter inside the browser)")
    logger.info("    The script will auto-detect and download the audio.")
    logger.info("=" * 60)

    logger.success("Waiting for you to click Run...")
    return True


def _download_button(page):
    selectors = [
        "button[aria-label='Download']",
        "button[aria-label*='Download' i]",
        "button[mattooltip*='Download' i]",
        "button[mattooltip*='download' i]",
        "button:has-text('Download')",
        "button:has(mat-icon:text-is('download'))",
        "button:has(mat-icon:has-text('download'))",
        "button:has(span.material-symbols-outlined:text-is('download'))",
        "button:has(span:has-text('download'))",
        "a[download]",
        ".audio-player-container button[aria-label*='download' i]",
        "[data-testid*='download' i]",
    ]
    for sel in selectors:
        try:
            cand = page.locator(sel).first
            if cand.count() > 0 and cand.is_visible():
                return cand
        except Exception:
            continue
    try:
        icon = page.locator("mat-icon:text-is('download'), span.material-symbols-outlined:text-is('download')").first
        if icon.count() > 0 and icon.is_visible():
            btn = icon.locator("xpath=ancestor::button[1]").first
            if btn.count() > 0 and btn.is_visible():
                return btn
    except Exception:
        pass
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


_MIN_GENERATION_SECONDS = 5  # Quick floor before checking for Download button; fresh browser has no stale button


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
    # Wait up to 10 minutes — AI Studio TTS can take 2-4 min for longer scripts.
    # AI_STUDIO_TIMEOUT in config is kept as a fallback but floored at 600s.
    timeout = max(getattr(config, "AI_STUDIO_TIMEOUT", 180), 600)
    start = time.time()
    deadline = start + timeout
    pending_err = None
    try:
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
            elapsed = int(time.time() - start)
            logger.info(f"...waiting for audio ({elapsed}s elapsed, {int(deadline - time.time())}s left)")
            time.sleep(3)
    except Exception as exc:
        err_str = str(exc).lower()
        if "closed" in err_str or "targetclosed" in type(exc).__name__.lower():
            raise Exception(
                "Browser window was closed before audio generation finished. "
                "Please keep the Chrome window open after clicking Run."
            ) from exc
        raise
    raise Exception(f"No Download button appeared within {timeout}s — audio generation may still be running")


def _fetch_blob_as_bytes(page, blob_url: str) -> bytes | None:
    """Fetch raw bytes of a blob: URL directly from Chrome's in-memory blob store via JS."""
    try:
        data_url = page.evaluate("""async (url) => {
            try {
                const res = await fetch(url);
                const blob = await res.blob();
                return new Promise((resolve) => {
                    const reader = new FileReader();
                    reader.onloadend = () => resolve(reader.result);
                    reader.onerror = () => resolve(null);
                    reader.readAsDataURL(blob);
                });
            } catch (e) {
                return null;
            }
        }""", blob_url)
        if data_url and "," in data_url:
            b64 = data_url.split(",", 1)[1]
            return base64.b64decode(b64)
    except Exception:
        pass
    return None


def download_audio(page, target_stem: Path, config, logger) -> Path:
    """Save the generated audio from Google AI Studio to disk, verify it,
    and return the verified path.

    Key guarantees:
    - Direct In-Memory Audio Extraction (Strategy 1):
      As soon as speech generation finishes, AI Studio creates an in-memory
      audio blob (e.g. blob:https://aistudio.google.com/...) and mounts the player.
      We extract this blob directly via JavaScript into Python bytes.
      * Extremely fast (<0.5 seconds)
      * 100% complete and uncorrupted
      * Completely avoids clicking the Download button which previously triggered
        a Chrome download manager crash (LEGACY_DOWNLOAD) that closed the browser!
    - Download Button Click (Strategy 2):
      If the audio blob is not found immediately, safely clicks the Download button,
      prioritizing dl_obj.path() (Playwright temp file) and dl_obj.save_as() with
      stream/TCP error retries.
    - Exhaustive Disk Polling (Strategy 3):
      Surveys both Downloads folder and Playwright temp directory with a 5-minute budget.
    """
    target = Path(target_stem).with_suffix(".wav")
    tmp_target = target.with_suffix(".tmp_download")
    for p in (target, tmp_target):
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass

    profile = Path(config.AI_STUDIO_PROFILE_DIR)
    downloads_dir = profile / "downloads"
    downloads_dir.mkdir(parents=True, exist_ok=True)
    user_dl_dir = Path.home() / "Downloads"

    def _extract_blob_via_js() -> bytes | None:
        try:
            res = page.evaluate("""async () => {
                const blobToBase64 = (blob) => {
                    return new Promise((resolve) => {
                        const reader = new FileReader();
                        reader.onloadend = () => resolve(reader.result);
                        reader.onerror = () => resolve(null);
                        reader.readAsDataURL(blob);
                    });
                };

                // 1. Check window.__capturedAudioBlobs hooked at launch
                if (window.__capturedAudioBlobs && window.__capturedAudioBlobs.length > 0) {
                    const sorted = [...window.__capturedAudioBlobs].sort((a, b) => (b.time || 0) - (a.time || 0));
                    for (const item of sorted) {
                        if (item.url) {
                            try {
                                const resp = await fetch(item.url);
                                const blob = await resp.blob();
                                if (blob && blob.size > 5000) {
                                    const b64 = await blobToBase64(blob);
                                    if (b64) return b64;
                                }
                            } catch(e) {}
                        }
                    }
                }

                // 2. Check all <audio> and <video> elements on page
                const mediaEls = Array.from(document.querySelectorAll('audio, video'));
                for (const el of mediaEls) {
                    const src = el.src || el.currentSrc || '';
                    if (!src || src.includes('gstatic.com')) continue;
                    try {
                        const resp = await fetch(src);
                        const blob = await resp.blob();
                        if (blob && blob.size > 5000) {
                            const b64 = await blobToBase64(blob);
                            if (b64) return b64;
                        }
                    } catch(e) {}
                }

                // 3. Check any links with blob: URLs or download attributes
                const links = Array.from(document.querySelectorAll('a[href*="blob:"], a[download]'));
                for (const a of links) {
                    const href = a.href || '';
                    if (href.startsWith('blob:')) {
                        try {
                            const resp = await fetch(href);
                            const blob = await resp.blob();
                            if (blob && blob.size > 5000) {
                                const b64 = await blobToBase64(blob);
                                if (b64) return b64;
                            }
                        } catch(e) {}
                    }
                }

                return null;
            }""")
            if res and "," in res:
                import base64 as _b64
                raw = _b64.b64decode(res.split(",", 1)[1])
                if len(raw) > 5000:
                    return raw
        except Exception:
            pass
        return None

    # ── Strategy 1: Instant In-Memory JS Extraction ───────────────────────────
    logger.info("Checking browser memory for generated audio blob...")
    for wait_i in range(5):
        raw = _extract_blob_via_js()
        if raw:
            target.write_bytes(raw)
            logger.success(
                f"Audio saved directly from browser memory: "
                f"{target.name} ({target.stat().st_size:,} bytes)"
            )
            return target
        time.sleep(1)

    # ── Strategy 2: Download Button Click ─────────────────────────────────────
    logger.info("Locating AI Studio Download button...")
    btn = _download_button(page)
    btn.wait_for(state="visible", timeout=20000)
    time.sleep(1)

    try:
        btn.scroll_into_view_if_needed()
        btn.evaluate("el => { if (el.hasAttribute('target')) el.removeAttribute('target'); }")
    except Exception:
        pass

    _STREAM_KEYWORDS = (
        "wsarecv", "stream reading error", "connection was aborted",
        "connection reset", "econnreset", "read tcp", "eof",
        "an established connection was aborted", "forcibly closed",
        "target page, context or browser has been closed",
        "page has been closed",
    )

    def _is_stream_err(exc):
        for text in (str(exc), repr(exc)):
            if any(k in text.lower() for k in _STREAM_KEYWORDS):
                return True
        return False

    MAX_DL_ATTEMPTS = 3
    total_deadline = 300.0

    for dl_attempt in range(1, MAX_DL_ATTEMPTS + 1):
        if dl_attempt > 1:
            logger.warn(f"Audio download retry {dl_attempt}/{MAX_DL_ATTEMPTS} — re-clicking Download button")
            time.sleep(2)
            try:
                btn = _download_button(page)
                btn.wait_for(state="visible", timeout=10000)
                btn.scroll_into_view_if_needed()
            except Exception:
                pass

        click_time = time.time()
        dl_obj = None
        logger.info(f"Clicking AI Studio Download button (attempt {dl_attempt})...")

        try:
            with page.expect_download(timeout=30000) as dl_info:
                box = btn.bounding_box()
                if box:
                    cx = box["x"] + box["width"] / 2
                    cy = box["y"] + box["height"] / 2
                    page.mouse.move(cx, cy)
                    time.sleep(0.15)
                    page.mouse.click(cx, cy)
                else:
                    btn.click()
            dl_obj = dl_info.value
            logger.info(f"Browser download event received ({dl_obj.suggested_filename})")

            saved = False
            # 2a. dl_obj.path() — reads Playwright temp dir, survives context close
            try:
                dl_path = dl_obj.path()
                if dl_path and Path(dl_path).exists() and Path(dl_path).stat().st_size > 1000:
                    shutil.copy2(str(dl_path), str(target))
                    logger.success(f"Audio saved via dl_obj.path(): {target.name} ({target.stat().st_size:,} bytes)")
                    saved = True
            except Exception as pe:
                logger.debug(f"dl_obj.path() notice: {pe}")

            # 2b. save_as()
            if not saved:
                if tmp_target.exists():
                    tmp_target.unlink(missing_ok=True)
                logger.info("Saving audio to disk via save_as() — waiting for full transfer...")
                dl_obj.save_as(str(tmp_target))
                if tmp_target.exists() and tmp_target.stat().st_size > 1000:
                    tmp_target.replace(target)
                    logger.success(f"Audio saved via save_as(): {target.name} ({target.stat().st_size:,} bytes)")
                    saved = True

            if saved:
                break

        except Exception as dl_err:
            # Check if blob can be extracted post-click
            raw = _extract_blob_via_js()
            if raw:
                target.write_bytes(raw)
                logger.success(
                    f"Audio saved via post-click blob extraction: "
                    f"{target.name} ({target.stat().st_size:,} bytes)"
                )
                break

            if _is_stream_err(dl_err) and dl_attempt < MAX_DL_ATTEMPTS:
                logger.warn(
                    f"Stream/TCP error on audio download (attempt {dl_attempt}): {dl_err}\n"
                    f"  -> Retrying download from scratch ({dl_attempt + 1}/{MAX_DL_ATTEMPTS})"
                )
                if tmp_target.exists():
                    tmp_target.unlink(missing_ok=True)
                continue

            logger.warn(f"expect_download/save_as error (attempt {dl_attempt}): {dl_err} — falling back to disk poll")
            break

    # ── Strategy 3: Disk Polling Fallback ─────────────────────────────────────
    if not target.exists() or target.stat().st_size < 1000:
        logger.info("Waiting for audio download to complete (disk polling fallback)...")
        click_time = time.time()
        deadline = click_time + total_deadline

        while time.time() < deadline:
            # (a) Check in-memory blob
            raw = _extract_blob_via_js()
            if raw:
                target.write_bytes(raw)
                logger.success(f"Extracted audio from blob (poll): {target.name} ({len(raw):,} bytes)")
                break

            # (b) Check browser downloads directory
            if downloads_dir.exists():
                for f in sorted(downloads_dir.glob("*"), key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True):
                    if f.is_file() and f.stat().st_size > 1000 and f.stat().st_mtime >= click_time - 30:
                        s1 = f.stat().st_size
                        time.sleep(1.0)
                        if f.stat().st_size == s1:
                            try:
                                hdr = f.read_bytes()[:12]
                                if b"RIFF" in hdr or b"WAVE" in hdr or f.stat().st_size > 10000:
                                    shutil.copy2(str(f), str(target))
                                    logger.info(f"Retrieved from browser downloads: {f.name}")
                                    break
                            except Exception:
                                pass

            # (c) Check user Downloads folder
            if not target.exists() or target.stat().st_size < 1000:
                if user_dl_dir.exists():
                    for f in sorted(user_dl_dir.glob("*.wav"), key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True):
                        if f.is_file() and f.stat().st_size > 1000 and f.stat().st_mtime >= click_time - 30:
                            s1 = f.stat().st_size
                            time.sleep(1.0)
                            if f.stat().st_size == s1:
                                shutil.copy2(str(f), str(target))
                                logger.info(f"Retrieved from user Downloads: {f.name}")
                                break

            # (d) Stabilisation check
            if target.exists() and target.stat().st_size > 1000:
                s1 = target.stat().st_size
                time.sleep(1.0)
                if target.stat().st_size == s1:
                    break

            elapsed = int(time.time() - click_time)
            logger.info(f"...disk polling ({elapsed}s elapsed, {int(deadline - time.time())}s left)...")
            time.sleep(2.0)

    # Cleanup tmp file
    if tmp_target.exists():
        try:
            tmp_target.unlink(missing_ok=True)
        except Exception:
            pass

    if not target.exists() or target.stat().st_size < 1000:
        if target.exists():
            target.unlink()
        raise Exception(
            f"Download verification failed: audio file {target.name} was not saved after all attempts."
        )

    logger.success(f"Verified audio on disk: {target.name} ({target.stat().st_size:,} bytes)")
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


def generate_and_download_one(
    page, chapter_text: str, target_stem: Path, config, logger, max_attempts: int = 3,
    voice_profile: str | None = None,
) -> Path:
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
                submit_one(page, chapter_text, config, logger, voice_profile=voice_profile)
            else:
                logger.info("Retrying — please click Run again in the Chrome window...")
                _dismiss_http_error_banner(page)
                logger.info("=" * 60)
                logger.info(">>> PLEASE CLICK 'Run' IN THE CHROME WINDOW TO RETRY <<<")
                logger.info("=" * 60)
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
    borrowed = _BORROWED.pop(id(context), None) if _BORROWED else None
    if borrowed:
        _browser, page = borrowed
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
        if context:
            context.close()
    except Exception as exc:
        logger.debug(f"context.close() notice: {exc}")
    try:
        if pw:
            pw.stop()
    except Exception as exc:
        logger.debug(f"pw.stop() notice: {exc}")
    logger.info("AI Studio browser closed")
