"""Google Flow prompt automation via Playwright.

Drives a real Chrome window (its own profile, so your login persists). For each
prompt it focuses the prompt box, pastes the prompt, and clicks the arrow
(Create) submit button. It does NOT download — Flow keeps every generated image
in your library. Just fires each prompt with a short delay between them.
"""
import hashlib
import json
import re
import time
from pathlib import Path
from playwright.sync_api import sync_playwright


# The Flow prompt box is a Slate contenteditable, not a textarea.
_PROMPT_SELECTORS = [
    "[data-slate-editor='true']",
    "[role='textbox'][contenteditable='true']",
    "[contenteditable='true']",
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


def profile_dirs(config):
    """Ordered list of persistent Chrome profile dirs (one per Google account).
    Falls back to the single primary profile when FLOW_PROFILE_DIRS is unset."""
    dirs = list(getattr(config, "FLOW_PROFILE_DIRS", []) or [])
    if not dirs:
        dirs = [config.FLOW_PROFILE_DIR]
    return [Path(d) for d in dirs]


def launch(config, logger, profile_dir=None):
    """Start the automation browser with a persistent profile (real Chrome,
    already logged in). ``profile_dir`` overrides the primary profile — used
    to rotate accounts when video credits run out."""
    profile = Path(profile_dir or config.FLOW_PROFILE_DIR)
    profile.mkdir(parents=True, exist_ok=True)

    logger.info(f"Launching Flow automation browser (profile: {profile.name})...")
    pw = sync_playwright().start()
    context = pw.chromium.launch_persistent_context(
        user_data_dir=str(profile),
        channel="chrome",
        headless=config.BROWSER_HEADLESS,
        slow_mo=config.BROWSER_SLOW_MO,
        accept_downloads=True,
        ignore_default_args=["--enable-automation"],
        args=[
            "--no-first-run",
            "--no-default-browser-check",
            "--start-maximized",
            "--disable-blink-features=AutomationControlled",
        ],
        no_viewport=True,
    )
    try:
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
    except Exception:
        pass
    page = context.pages[0] if context.pages else context.new_page()
    return pw, context, page


def _in_editor(page):
    """True only when the real Flow prompt box (Slate editor) is present."""
    try:
        el = page.locator("[data-slate-editor='true'], [role='textbox'][contenteditable='true']").first
        return el.is_visible(timeout=1500)
    except Exception:
        return False


def ensure_ready(page, config, logger):
    """Navigate to Flow, click 'New project' if on the projects page, then wait
    for the prompt box (also allows a one-time manual login)."""
    logger.info(f"Opening Google Flow: {config.GOOGLE_FLOW_URL}")
    try:
        page.goto(config.GOOGLE_FLOW_URL, timeout=60000)
    except Exception as exc:
        # Flow is a heavy SPA with ongoing background activity — Playwright's
        # "load" event sometimes never fires even though the page is usable.
        # Don't treat that alone as fatal; fall through to the polling loop
        # below, which checks the actual DOM state rather than the load event.
        logger.warn(f"page.goto() didn't confirm 'load' in time ({exc}); checking DOM state anyway.")
    time.sleep(4)

    logger.info("Waiting for the Flow editor (will click 'New project' if needed)...")
    deadline = time.time() + 300
    while time.time() < deadline:
        # If the real prompt box (Slate editor) is here, we're in the editor — done.
        if _in_editor(page):
            logger.success("Flow is ready — prompt box found")
            return True
        # Otherwise we're on the projects page — click 'New project'.
        if _try_open_project(page, logger):
            time.sleep(4)
            continue
        logger.info("Not in editor yet — log in / a 'New project' button should appear...")
        time.sleep(4)
    raise Exception("Flow editor never appeared — make sure you are logged in")


def _robust_click(el):
    """Click an element even if an overlay sits on top of it."""
    try:
        el.click(timeout=3000)
        return True
    except Exception:
        pass
    try:
        el.click(timeout=3000, force=True)   # bypass actionability / overlay
        return True
    except Exception:
        pass
    try:
        el.evaluate("e => e.click()")         # direct DOM click
        return True
    except Exception:
        return False


def _try_open_project(page, logger):
    """Click the 'New project' button (or open a project) to enter the editor."""
    candidates = [
        page.locator("button:has-text('New project')"),
        page.get_by_role("button", name=re.compile(r"new project", re.IGNORECASE)),
        page.locator("button:has(i:text-is('add_2'))"),   # the add_2 icon button
    ]
    for loc in candidates:
        try:
            el = loc.first
            if el.is_visible(timeout=1500):
                el.scroll_into_view_if_needed(timeout=2000)
                if _robust_click(el):
                    logger.success("Clicked 'New project'")
                    return True
        except Exception:
            continue
    return False


# ─────────────────────────────────────────────────────────────────────────────
#  Output settings menu (Image vs Video mode, aspect, count, model, duration)
# ─────────────────────────────────────────────────────────────────────────────
# The settings button sits at the top of the prompt box and reads e.g.
# "Video · 6s crop_9_16 1x". Clicking it opens a radix dropdown menu whose rows
# are role="tab" buttons (Image/Video, Frames/Ingredients, 9:16/16:9, 1x..x4,
# duration 4s/6s/8s/10s) plus a nested model dropdown button ("Omni Flash").
# Tabs expose data-state="active"/aria-selected, so selection is idempotent.

# Map human-readable settings values to the radix trigger-id suffixes seen in
# the live DOM (ids look like "radix-:r25:-trigger-PORTRAIT").
_ASPECT_SUFFIX = {"9:16": "PORTRAIT", "16:9": "LANDSCAPE"}


def _settings_button(page):
    """The menu button at the top of the prompt box showing the current output
    settings. Its label depends on the mode — image mode shows the model name
    (e.g. '🍌 Nano Banana Pro crop_16_9 1x'), video mode shows e.g.
    'Video · 8s crop_9_16 1x' — so the reliable marker is the crop_* aspect
    icon it always contains (the model dropdown inside the open menu has an
    arrow_drop_down icon instead, never crop_*)."""
    btn = page.locator(
        "button[aria-haspopup='menu']:has(i:text-matches('^crop_'))"
    ).first
    try:
        btn.wait_for(state="visible", timeout=5000)
        return btn
    except Exception:
        pass
    # Fallback: any menu button near the prompt box.
    btn = page.locator("button[aria-haspopup='menu']").first
    btn.wait_for(state="visible", timeout=5000)
    return btn


def _open_settings_menu(page):
    """Click the settings button and return the open radix menu locator.

    Uses the most recently opened menu (.last — radix stacks popovers) and
    verifies it actually is the output-settings menu (it contains role=tab
    rows), so a wrong dropdown never gets silently driven."""
    btn = _settings_button(page)
    if not _robust_click(btn):
        raise Exception("Could not click the Flow output-settings button")
    menu = page.locator("div[role='menu'][data-radix-menu-content]").last
    menu.wait_for(state="visible", timeout=5000)
    try:
        menu.locator("[role='tab']").first.wait_for(state="visible", timeout=3000)
    except Exception:
        raise Exception(
            f"Opened a menu without settings tabs (wrong button?): "
            f"{(menu.inner_text() or '')[:120]!r}")
    return menu


def _dump_menu_state(page, logger):
    """Log every visible tab label + state for diagnosis when selection fails."""
    try:
        tabs = page.evaluate(
            """() => [...document.querySelectorAll("[role=tab]")]
                .filter(e => e.offsetParent !== null)
                .map(e => `${(e.innerText||'').trim().replace(/\\n/g,' ')}[${e.getAttribute('data-state')}]`)"""
        )
        logger.warn(f"Settings menu tabs seen: {tabs}")
    except Exception:
        pass


def _tab_is_active(tab):
    try:
        return (tab.get_attribute("data-state") == "active"
                or tab.get_attribute("aria-selected") == "true")
    except Exception:
        return False


def _select_tab(menu, page, label, id_suffix, logger, exact=False):
    """Select a role=tab entry in the settings menu, idempotently.

    exact=True matches the tab by its exact visible label — REQUIRED for the
    count ('1x'…'x4') and duration ('4s'…'10s') rows, whose numeric trigger-ids
    collide across rows (count 'trigger-4' = x4, duration 'trigger-4' = 4s —
    an id match would click x4 when asked for 4s). Other rows prefer the
    stable trigger-id suffix, falling back to an unanchored label match (the
    accessible name includes icon ligature text, e.g. 'play_circle Video')."""
    if exact:
        tab = menu.get_by_role("tab", name=label, exact=True).first
        tab.wait_for(state="visible", timeout=3000)
    else:
        # Ends-with match: 'trigger-LANDSCAPE' must not also hit
        # 'trigger-LANDSCAPE_4_3' (image mode has five aspect tabs).
        tab = menu.locator(f"[role='tab'][id$='trigger-{id_suffix}' i]").first
        try:
            tab.wait_for(state="visible", timeout=3000)
        except Exception:
            tab = menu.get_by_role("tab", name=re.compile(re.escape(label), re.IGNORECASE)).first
            tab.wait_for(state="visible", timeout=3000)

    if _tab_is_active(tab):
        return True
    _robust_click(tab)
    deadline = time.time() + 3
    while time.time() < deadline:
        if _tab_is_active(tab):
            logger.info(f"Settings: selected '{label}'")
            return True
        time.sleep(0.2)
    _dump_menu_state(page, logger)
    raise Exception(f"Settings tab '{label}' never became active")


def _select_model(menu, page, model_name, logger):
    """Pick the generation model from the nested dropdown inside the menu."""
    btn = menu.locator("button[aria-haspopup='menu']:has(i:text-is('arrow_drop_down'))").first
    btn.wait_for(state="visible", timeout=3000)
    current = (btn.inner_text() or "").strip()
    if model_name.lower() in current.lower():
        return True
    _robust_click(btn)
    item = page.get_by_role("menuitem", name=re.compile(re.escape(model_name), re.IGNORECASE)).first
    try:
        item.wait_for(state="visible", timeout=5000)
    except Exception:
        try:
            items = page.evaluate(
                """() => [...document.querySelectorAll('[role=menuitem]')]
                    .filter(e => e.offsetParent !== null)
                    .map(e => (e.innerText||'').trim().replace(/\\n/g,' '))"""
            )
            logger.warn(f"Model menu items seen: {items}")
        except Exception:
            pass
        raise Exception(f"Model '{model_name}' not found in Flow's model dropdown")
    _robust_click(item)
    time.sleep(0.4)
    logger.info(f"Settings: selected model '{model_name}'")
    return True


def configure_output(page, mode, config, logger, _retry=True):
    """Put Flow's prompt box into 'video' or 'image' generation mode.

    video: Video tab -> aspect (FLOW_VIDEO_ASPECT) -> count (FLOW_VIDEO_COUNT)
           -> model (FLOW_VIDEO_MODEL) -> duration (FLOW_VIDEO_DURATION).
    image: Image tab only (image aspect/count are left as the profile had them).
    """
    logger.info(f"Configuring Flow output mode: {mode}")
    try:
        menu = _open_settings_menu(page)
        if mode == "video":
            _select_tab(menu, page, "Video", "VIDEO", logger)
            time.sleep(0.4)  # menu re-renders its video-specific rows
            aspect = getattr(config, "FLOW_VIDEO_ASPECT", "16:9")
            _select_tab(menu, page, aspect, _ASPECT_SUFFIX.get(aspect, "LANDSCAPE"), logger)
            count = getattr(config, "FLOW_VIDEO_COUNT", "1x")
            _select_tab(menu, page, count, None, logger, exact=True)
            _select_model(menu, page, getattr(config, "FLOW_VIDEO_MODEL", "Omni Flash"), logger)
            duration = getattr(config, "FLOW_VIDEO_DURATION", "4s")
            _select_tab(menu, page, duration, None, logger, exact=True)
        else:
            _select_tab(menu, page, "Image", "IMAGE", logger)
        _dismiss_menus(page)

        # Verify the settings button label reflects the requested mode.
        # Video mode labels the button 'Video · 8s …'; image mode labels it
        # with the model name (e.g. '🍌 Nano Banana Pro crop_16_9 1x') and
        # never contains the word 'Video'.
        label = (_settings_button(page).inner_text() or "").strip()
        is_video_label = bool(re.search(r"\bVideo\b", label))
        if is_video_label != (mode == "video"):
            raise Exception(f"Settings button reads {label!r} after configuring {mode!r}")
        logger.success(f"Flow output configured: {label.replace(chr(10), ' ')}")
        return True
    except Exception as exc:
        _dismiss_menus(page)
        if _retry:
            logger.warn(f"configure_output({mode}) failed once ({exc}) — retrying")
            time.sleep(1)
            return configure_output(page, mode, config, logger, _retry=False)
        raise


def resolve_video_cfg(item: dict, episode_meta: dict, config) -> tuple:
    """Resolve (duration_str, aspect, model, count) for a video clip.

    Priority chain (highest wins):
      1. Per-clip fields on the parsed image item  (CLIP_SECONDS / CLIP_ASPECT / CLIP_MODEL)
      2. Episode-level metadata from the txt file  (FLOW_VIDEO_DURATION / FLOW_VIDEO_ASPECT …)
      3. config.py fallback

    ``duration_str`` is the Flow tab label (e.g. "8s") — always a string even
    when the source value came from the numeric CLIP_SECONDS field.
    """
    def _dur_str(val):
        """Normalise any duration representation to the Flow tab label format."""
        if val is None:
            return None
        s = str(val).strip().lower()
        # numeric (e.g. 8 or 8.0) → "8s"
        try:
            n = float(re.match(r"[\d.]+", s).group())
            return f"{int(n)}s" if n == int(n) else f"{n}s"
        except (AttributeError, ValueError):
            return str(val).strip()   # already a label like "8s"

    # 1. Per-clip
    clip_sec = item.get("clip_seconds")         # float, from CLIP_SECONDS: 8
    dur_str  = _dur_str(clip_sec)
    aspect   = item.get("clip_aspect")
    model    = item.get("clip_model")
    count    = item.get("clip_count")

    # 2. Episode-level meta
    if dur_str is None:
        dur_str = _dur_str(episode_meta.get("flow_video_duration"))
    if aspect is None:
        aspect = episode_meta.get("flow_video_aspect")
    if model is None:
        model = episode_meta.get("flow_video_model")
    if count is None:
        count = episode_meta.get("flow_video_count")

    # 3. config.py fallback
    if dur_str is None:
        dur_str = getattr(config, "FLOW_VIDEO_DURATION", "4s")
    if aspect is None:
        aspect = getattr(config, "FLOW_VIDEO_ASPECT", "16:9")
    if model is None:
        model = getattr(config, "FLOW_VIDEO_MODEL", "Omni Flash")
    if count is None:
        count = getattr(config, "FLOW_VIDEO_COUNT", "1x")

    return dur_str, aspect, model, count


def configure_output_for_item(page, item: dict, episode_meta: dict, config, logger,
                              current_cfg: tuple | None = None) -> tuple:
    """Configure Flow for a specific video clip, skipping the menu entirely when
    settings are unchanged from ``current_cfg``.

    Returns the resolved ``(duration_str, aspect, model, count)`` tuple so the
    caller can store it as the new ``current_cfg`` for the next clip.
    """
    target = resolve_video_cfg(item, episode_meta, config)
    dur_str, aspect, model, count = target

    if current_cfg == target:
        logger.info(
            f"Flow video cfg unchanged ({dur_str} / {aspect} / {model} / {count}) "
            f"— skipping menu"
        )
        return target

    logger.info(
        f"Configuring Flow for clip {item.get('number')} "
        f"→ duration={dur_str}  aspect={aspect}  model={model}  count={count}"
    )
    try:
        menu = _open_settings_menu(page)
        _select_tab(menu, page, "Video", "VIDEO", logger)
        time.sleep(0.4)
        _select_tab(menu, page, aspect, _ASPECT_SUFFIX.get(aspect, "LANDSCAPE"), logger)
        _select_tab(menu, page, count, None, logger, exact=True)
        _select_model(menu, page, model, logger)
        _select_tab(menu, page, dur_str, None, logger, exact=True)
        _dismiss_menus(page)

        label = (_settings_button(page).inner_text() or "").strip()
        is_video_label = bool(re.search(r"\bVideo\b", label))
        if not is_video_label:
            raise Exception(
                f"Settings button reads {label!r} — expected Video mode after configure_output_for_item"
            )
        logger.success(f"Flow clip cfg applied: {label.replace(chr(10), ' ')}")
    except Exception as exc:
        _dismiss_menus(page)
        logger.warn(
            f"configure_output_for_item failed ({exc}) — retrying with generic configure_output"
        )
        configure_output(page, "video", config, logger)
    return target


def _submit_button(page):
    """The arrow submit button = the one containing the 'arrow_forward' icon."""
    return page.locator("button:has(i:text-is('arrow_forward'))").last


def _click_submit(page, logger):
    """Click the arrow (Create) button once it is enabled."""
    btn = _submit_button(page)
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            if btn.get_attribute("aria-disabled") != "true":
                btn.scroll_into_view_if_needed(timeout=2000)
                btn.click()
                logger.info("Clicked the arrow (Create) submit button")
                return True
        except Exception:
            pass
        time.sleep(0.3)
    # Fallback: keyboard submit
    try:
        page.keyboard.press("Control+Enter")
        logger.info("Submitted via Ctrl+Enter (fallback)")
        return True
    except Exception:
        return False


def submit_one(page, image_item, config, logger):
    """Paste one prompt into the box and click submit. No download."""
    logger.info(f"Flow prompt {image_item['number']} ({image_item['timestamp']})")

    box = _find(page, _PROMPT_SELECTORS, timeout=15000)
    if not box:
        raise Exception("Cannot find the prompt box")

    # focus + clear
    box.click()
    time.sleep(0.2)
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    time.sleep(0.3)

    # paste the prompt (insert_text behaves like a paste; Slate registers it)
    page.keyboard.insert_text(image_item["prompt"])
    time.sleep(0.6)

    # if the submit button never enabled, retype with real keystrokes
    if _submit_button(page).get_attribute("aria-disabled") == "true":
        box.click()
        page.keyboard.press("Control+a")
        page.keyboard.press("Delete")
        time.sleep(0.2)
        box.press_sequentially(image_item["prompt"], delay=3)
        time.sleep(0.6)

    if not _click_submit(page, logger):
        raise Exception("The Create button never enabled / could not submit")

    logger.success(f"Submitted prompt {image_item['number']}")
    return True


def _generated_images(page):
    return page.locator("img[alt='Generated image']")


def _dismiss_menus(page):
    """Make sure no context menu / submenu is left open before the next action."""
    for _ in range(2):
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        time.sleep(0.1)
    try:
        page.mouse.move(8, 8)  # move pointer away from any hover target
    except Exception:
        pass
    time.sleep(0.15)


def download_image(page, img, target, config, logger):
    """Download the image at 1K only.

    1K is a direct file fetch on Flow's side — no upscale step, so it's a
    single fast attempt with a short timeout, nothing to verify, no fallback.
    (We deliberately never touch the 2K "upscale" path: it can hang without
    ever firing the download, and its success/failure toasts are unreliable —
    not worth the added latency and failure modes for a resolution bump.)"""
    res = getattr(config, "FLOW_DOWNLOAD_RES", "1K") or "1K"
    if res != "1K":
        logger.warn(f"FLOW_DOWNLOAD_RES is {res!r}, but this agent only downloads 1K — using 1K.")
        res = "1K"
    return _download_image_at(page, img, target, res, logger, download_timeout_ms=30000)


def _download_image_at(page, img, target, res, logger, download_timeout_ms=90000):
    """Right-click the image -> Download -> chosen resolution; save the file.

    Self-contained: clears any prior menu state first and waits for each menu
    level to actually appear, so it works reliably across many images in a row.
    """
    # 1. Clean slate, then right-click the image
    _dismiss_menus(page)
    img.scroll_into_view_if_needed(timeout=4000)
    img.hover()
    time.sleep(0.15)
    img.click(button="right")

    # 2. Wait for the context menu's Download item to actually appear
    dl_item = page.get_by_role("menuitem", name=re.compile("download", re.IGNORECASE)).first
    try:
        dl_item.wait_for(state="visible", timeout=8000)
    except Exception:
        # retry the right-click once
        img.click(button="right")
        dl_item.wait_for(state="visible", timeout=8000)

    # 3. Hover Download to open the resolution submenu (do NOT click it)
    dl_item.hover()
    time.sleep(0.35)

    # 4. Wait for the exact resolution row (span reading e.g. "1K"), then click it
    option = page.locator(f"[role=menuitem]:has(span:text-is('{res}'))").first
    try:
        option.wait_for(state="visible", timeout=6000)
    except Exception:
        # submenu didn't open — re-hover Download and diagnose
        dl_item.hover()
        time.sleep(1.0)
        try:
            items = page.evaluate(
                """() => [...document.querySelectorAll('[role=menuitem]')]
                    .filter(e => e.offsetParent !== null)
                    .map(e => (e.innerText||'').trim().replace(/\\n/g,' '))"""
            )
            logger.warn(f"Resolution submenu items seen: {items}")
        except Exception:
            pass
        option = page.locator(f"[role=menuitem]:has(span:text-is('{res}'))").first
        option.wait_for(state="visible", timeout=6000)

    option.hover()
    time.sleep(0.15)
    with page.expect_download(timeout=download_timeout_ms) as dl_info:
        option.click()
    download = dl_info.value
    download.save_as(str(target))

    _dismiss_menus(page)

    if target.stat().st_size == 0:
        target.unlink()
        raise Exception("Downloaded file is 0 bytes")
    logger.success(f"Downloaded {res}: {target.name} ({target.stat().st_size:,} bytes)")
    return target


def _tile_media_ids(page, media="image"):
    """Ordered unique media-ids of every generated tile of the given kind.

    media="image": img[alt='Generated image'] tiles (id from the src name= param).
    media="video": <video> tiles (id from src/currentSrc/poster name= param,
    falling back to the raw src)."""
    if media == "video":
        js = """() => [...document.querySelectorAll('video')].map(v => {
            const src = v.src || v.currentSrc || v.poster || '';
            const m = src.match(/[?&]name=([^&]+)/);
            return m ? m[1] : src;
        }).filter(Boolean)"""
    else:
        js = """() => [...document.querySelectorAll("img[alt='Generated image']")].map(im => {
            const m = (im.src || '').match(/[?&]name=([^&]+)/);
            return m ? m[1] : im.src;
        })"""
    try:
        return page.evaluate(js)
    except Exception:
        return []


def _wait_for_new_media(page, before_ids, config, logger, media="image"):
    """Wait until a generated tile with a NEW media-id appears; return that id.

    Robust against Flow's lazy-loaded grid: we identify the tile by its unique
    media-id (from the tile's src), not by position. Videos get a much longer
    timeout (config.VIDEO_TIMEOUT) than images (config.IMAGE_TIMEOUT).
    """
    timeout = config.VIDEO_TIMEOUT if media == "video" else config.IMAGE_TIMEOUT
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(2)
        new = [m for m in _tile_media_ids(page, media) if m and m not in before_ids]
        if new:
            logger.success(f"New {media} appeared")
            return new[0]
        logger.info(f"...generating ({int(deadline - time.time())}s left)")
    if media == "video":
        try:
            census = page.evaluate(
                """() => [...document.querySelectorAll('video')]
                    .map(v => (v.src || v.currentSrc || v.poster || '(no src)').slice(0, 120))"""
            )
            logger.warn(f"<video> elements on page at timeout: {census}")
        except Exception:
            pass
    raise Exception(f"No new {media} appeared within {timeout}s")


def download_video(page, tile, target, config, logger, download_timeout_ms=120000):
    """Right-click the video tile -> Download; save the mp4 at the configured resolution.

    FLOW_VIDEO_DOWNLOAD_RES selects the quality submenu row:
      "1080p"  → "1080p  Upscaled"  (higher quality, free tier — no Upgrade badge)
      "720p"   → "720p   Original Size"
      "270p"   → "270p   Animated GIF"
    Falls back to "720p" automatically if the configured resolution row is not
    visible (e.g. the account doesn't have that tier unlocked)."""
    _dismiss_menus(page)

    # Flow keeps generated <video> elements hidden (preload="none"; the visible
    # thumbnail is a separate element and the video only shows on hover), so
    # normal hover/right-click actionability fails. Try the pointer path first,
    # then fall back to dispatching a contextmenu event straight at the node —
    # dispatch_event ignores visibility.
    def _context_click(el):
        try:
            el.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        try:
            el.hover(timeout=2000)
            time.sleep(0.15)
            el.click(button="right", timeout=3000)
        except Exception:
            el.dispatch_event("contextmenu")

    _context_click(tile)
    dl_item = page.get_by_role("menuitem", name=re.compile("download", re.IGNORECASE)).first
    try:
        dl_item.wait_for(state="visible", timeout=8000)
    except Exception:
        _context_click(tile)
        dl_item.wait_for(state="visible", timeout=8000)

    # Hover Download to open the quality submenu, then pick the configured
    # resolution row.  The DOM renders each row's text as e.g. "1080p\nUpscaled"
    # (resolution on one line, label on the next), so we match on the resolution
    # prefix only — this handles both "720p\nOriginal Size" and "1080p\nUpscaled".
    # If the row has an "Upgrade" button (4K paid tier) it is still visible but
    # clicking it would just open the paywall, so we avoid it.
    res = getattr(config, "FLOW_VIDEO_DOWNLOAD_RES", "1080p") or "1080p"
    fallback_res = "720p"

    def _find_option(resolution):
        """Return the first visible menuitem whose text starts with ``resolution``
        and does NOT contain the word 'Upgrade' (paid-only rows)."""
        return page.locator("[role=menuitem]").filter(
            has_text=re.compile(r"^\s*" + re.escape(resolution), re.IGNORECASE)
        ).filter(
            has_not_text=re.compile(r"\bUpgrade\b", re.IGNORECASE)
        ).first

    dl_item.hover()
    option = _find_option(res)
    try:
        option.wait_for(state="visible", timeout=8000)
    except Exception:
        # submenu didn't open — re-hover and diagnose
        dl_item.hover()
        time.sleep(1.0)
        try:
            items = page.evaluate(
                """() => [...document.querySelectorAll('[role=menuitem]')]
                    .filter(e => e.offsetParent !== null)
                    .map(e => (e.innerText||'').trim().replace(/\n/g,' '))"""
            )
            logger.warn(f"Video download menu items seen: {items}")
        except Exception:
            pass
        try:
            option.wait_for(state="visible", timeout=8000)
        except Exception:
            if res != fallback_res:
                logger.warn(
                    f"Resolution '{res}' not available in download menu — "
                    f"falling back to '{fallback_res}'"
                )
                option = _find_option(fallback_res)
                option.wait_for(state="visible", timeout=8000)
            else:
                raise

    option.hover()
    time.sleep(0.15)
    with page.expect_download(timeout=download_timeout_ms) as dl_info:
        option.click()
    download = dl_info.value
    suggested = download.suggested_filename or ""
    download.save_as(str(target))
    _dismiss_menus(page)

    if target.stat().st_size == 0:
        target.unlink()
        raise Exception("Downloaded video is 0 bytes")
    if suggested and not suggested.lower().endswith(target.suffix.lower()):
        logger.warn(f"Flow suggested {suggested!r}; saved as {target.name}")
    logger.success(f"Downloaded video: {target.name} ({target.stat().st_size:,} bytes)")
    return target


def target_path(image_item, image_dir):
    """Canonical on-disk path for a generated media item (.mp4 for video prompts)."""
    ts_clean = image_item["timestamp"].replace(":", "-")
    ext = "mp4" if image_item.get("media_type") == "video" else "png"
    return Path(image_dir) / f"{image_item['number']}_{ts_clean}.{ext}"


def generate_and_download_one(page, image_item, image_dir, progress, config, logger, force=False):
    """Per-image: submit one prompt, capture the new image by its media-id, and
    download exactly that tile at the configured resolution.

    When force=True, regenerate even if progress thinks it is done — used by the
    verification pass to re-create a file that is missing from disk.
    """
    target = target_path(image_item, image_dir)
    if not force and (target.exists() or progress.is_image_done(image_item["id"])):
        logger.info(f"Already done, skipping: {target.name}")
        return target

    media = "video" if image_item.get("media_type") == "video" else "image"

    # 1. Snapshot existing media-ids, submit, wait for the NEW one
    before_ids = set(_tile_media_ids(page, media))
    if media == "video":
        # A stray image tile must never satisfy the video wait (and vice versa),
        # so also fold the other kind's ids into the snapshot.
        before_ids |= set(_tile_media_ids(page, "image"))
    submit_one(page, image_item, config, logger)
    new_id = _wait_for_new_media(page, before_ids, config, logger, media)
    time.sleep(1)  # let it settle at full resolution

    # 2. Download exactly that tile (located by its unique media-id)
    if media == "video":
        # Generated <video> tiles exist in the DOM but stay hidden until
        # hovered — wait for attachment, not visibility.
        tile = page.locator(
            f"video[src*='{new_id}'], video[poster*='{new_id}']").first
        tile.wait_for(state="attached", timeout=8000)
        download_video(page, tile, target, config, logger)
    else:
        tile = page.locator(f"img[src*='{new_id}']").first
        tile.wait_for(state="visible", timeout=8000)
        download_image(page, tile, target, config, logger)

    # 2b. Guard against the download mix-up that produced wrong/duplicate images:
    #     a byte-identical copy of another image means the wrong tile was saved.
    dup = _duplicate_of(target, image_dir)
    if dup:
        target.unlink()
        raise Exception(f"Downloaded {media} is identical to {dup} — wrong tile saved; retrying")

    # 3. Record progress (image + media id, so re-runs never duplicate)
    progress.mark_media_downloaded(new_id)
    progress.mark_image_done(image_item["id"])
    return target


def _duplicate_of(target, image_dir):
    """Return the name of an existing image that is byte-identical to ``target``
    (excluding target itself), or None. Byte-identical files are always a download
    bug, never intentional similarity."""
    try:
        h = hashlib.md5(Path(target).read_bytes()).hexdigest()
    except Exception:
        return None
    for p in Path(image_dir).iterdir():
        if p.name == Path(target).name or p.suffix.lower() not in (".png", ".jpeg", ".jpg", ".mp4"):
            continue
        try:
            if hashlib.md5(p.read_bytes()).hexdigest() == h:
                return p.name
        except Exception:
            continue
    return None


def close(pw, context, logger):
    try:
        context.close()
    except Exception:
        pass
    try:
        pw.stop()
    except Exception:
        pass
    logger.info("Flow browser closed")
