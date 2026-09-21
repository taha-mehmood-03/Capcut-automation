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
class CreditExhaustedException(Exception):
    """Raised when Google Flow credits or generation limit are exhausted."""
    pass


# Flow uses ProseMirror contenteditable editor in current versions, with Slate as fallback.
_PROMPT_SELECTORS = [
    ".ProseMirror[contenteditable='true']",
    "div.ProseMirror",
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
    try:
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
                "--disable-gpu-memory-buffer-video-frames",
                "--disable-features=AudioServiceOutOfProcess",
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
    except Exception:
        try:
            pw.stop()
        except Exception:
            pass
        raise


def _in_editor(page):
    """True only when the real Flow prompt box (ProseMirror or Slate editor) is present."""
    try:
        el = page.locator(
            ".ProseMirror[contenteditable='true'], "
            "div.ProseMirror, "
            "[data-slate-editor='true'], "
            "[role='textbox'][contenteditable='true'], "
            "div[contenteditable='true']"
        ).first
        return el.is_visible(timeout=1500)
    except Exception:
        return False


def ensure_ready(page, config, logger):
    """Navigate to Flow, click 'New project' if on the projects page, then wait
    for the prompt box (also allows a one-time manual login)."""
    if page is None or page.is_closed():
        raise Exception("Cannot ensure_ready: browser page is closed")

    logger.info(f"Opening Google Flow: {config.GOOGLE_FLOW_URL}")
    try:
        page.goto(config.GOOGLE_FLOW_URL, wait_until="domcontentloaded", timeout=45000)
    except Exception as exc:
        exc_str = str(exc).lower()
        if "closed" in exc_str or "target" in exc_str or page.is_closed():
            raise Exception(f"Browser/page closed during navigation: {exc}")
        # Flow is a heavy SPA with ongoing background activity — Playwright's
        # "load" event sometimes never fires even though the page is usable.
        # Don't treat that alone as fatal; fall through to the polling loop
        # below, which checks the actual DOM state rather than the load event.
        logger.warn(f"page.goto() didn't confirm 'domcontentloaded' in time ({exc}); checking DOM state anyway.")
    time.sleep(2)

    logger.info("Waiting for the Flow editor (will click 'New project' if needed)...")
    deadline = time.time() + 300
    while time.time() < deadline:
        if page.is_closed():
            raise Exception("Browser/page was closed while waiting for Flow editor")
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
    """Click 'New project' button or open the first existing project to enter the editor."""
    candidates = [
        page.locator("button:has-text('New project')"),
        page.get_by_role("button", name=re.compile(r"new project", re.IGNORECASE)),
        page.locator("button:has(mat-icon:text-is('add'))"),
        page.locator("button:has(i:text-is('add_2'))"),
        page.locator("flow-project-card, .project-card, mat-card"),
    ]
    for loc in candidates:
        try:
            el = loc.first
            if el.is_visible(timeout=1500):
                el.scroll_into_view_if_needed(timeout=2000)
                if _robust_click(el):
                    logger.success(f"Entered project via {loc}")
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
    """The menu button at the top of the prompt box showing the current output settings."""
    for sel in [
        "button.settings-trigger-button",
        "button[aria-label='Settings trigger']",
        "button:has(.settings-summary)",
        "button[aria-haspopup='menu']:has(i:text-matches('^crop_'))",
        "button:has(mat-icon:text-matches('^crop_'))",
    ]:
        try:
            btn = page.locator(sel).last
            if btn.is_visible(timeout=1000):
                return btn
        except Exception:
            continue
    # Fallback search
    btn = page.locator("button.settings-trigger-button, button[aria-label='Settings trigger']").first
    btn.wait_for(state="visible", timeout=4000)
    return btn


def _open_settings_menu(page):
    """Open the Flow settings overlay and wait until its toggles are actually visible."""
    overlay = page.locator("flow-prompt-box-settings, .settings-content-overlay").first
    first_tog = overlay.locator("mat-button-toggle").first
    try:
        if overlay.is_visible(timeout=200) and first_tog.is_visible(timeout=200):
            return overlay
    except Exception:
        pass

    btn = _settings_button(page)
    _robust_click(btn)

    try:
        first_tog.wait_for(state="visible", timeout=6000)
        return overlay
    except Exception:
        # If click didn't open, re-click settings button and wait
        _robust_click(btn)
        first_tog.wait_for(state="visible", timeout=6000)
        return overlay


def _dump_menu_state(page, logger):
    """Log every visible tab label + state for diagnosis when selection fails."""
    try:
        tabs = page.evaluate(
            """() => {
                const matToggles = [...document.querySelectorAll('mat-button-toggle')]
                    .filter(e => e.offsetParent !== null)
                    .map(e => `${(e.innerText||'').trim().replace(/\\n/g,' ')}[checked=${e.classList.contains('mat-button-toggle-checked')}]`);
                const radixTabs = [...document.querySelectorAll('[role=tab]')]
                    .filter(e => e.offsetParent !== null)
                    .map(e => `${(e.innerText||'').trim().replace(/\\n/g,' ')}[${e.getAttribute('data-state')}]`);
                return [...matToggles, ...radixTabs];
            }"""
        )
        logger.warn(f"Settings menu items seen: {tabs}")
    except Exception:
        pass


def _tab_is_active(el):
    try:
        if el.get_attribute("aria-checked") == "true":
            return True
        if el.get_attribute("data-state") == "active":
            return True
        if el.get_attribute("aria-selected") == "true":
            return True
        cls = el.get_attribute("class") or ""
        if "mat-button-toggle-checked" in cls:
            return True
        anc_cls = el.locator("xpath=ancestor-or-self::mat-button-toggle[1]").first.get_attribute("class") or ""
        if "mat-button-toggle-checked" in anc_cls:
            return True
    except Exception:
        pass
    return False


def _normalize_label(label: str) -> list[str]:
    """Return all valid representations of a toggle label for robust matching."""
    s = str(label).strip().lower()
    # Count: '1x' -> ['x1', '1x']
    if s in ("1", "1x", "x1"):
        return ["x1", "1x"]
    if s in ("2", "2x", "x2"):
        return ["x2", "2x"]
    if s in ("3", "3x", "x3"):
        return ["x3", "3x"]
    if s in ("4", "4x", "x4"):
        return ["x4", "4x"]
    # Duration: '8s' -> ['8s', '8 sec']
    dur_m = re.match(r"^(\d+)\s*s(?:ec)?$", s)
    if dur_m:
        sec = dur_m.group(1)
        return [f"{sec}s", f"{sec} sec"]
    return [s]


def _select_tab(menu, page, label, id_suffix, logger, exact=False):
    """Select a toggle or tab entry in the settings menu idempotently."""
    clean_label = str(label).strip()
    aliases = _normalize_label(clean_label)

    # 1. Angular mat-button-toggle (current Flow UI)
    try:
        toggles = menu.locator("mat-button-toggle")
        if toggles.count() == 0:
            toggles.first.wait_for(state="visible", timeout=3000)
        cnt = toggles.count()
        if cnt > 0:
            for i in range(cnt):
                tog = toggles.nth(i)
                txt = (tog.inner_text() or "").replace("\n", " ").strip()
                txt_lower = txt.lower()
                tokens = txt_lower.split()

                matched = False
                for a in aliases:
                    if exact:
                        if a in tokens or txt_lower == a or txt_lower.endswith(a):
                            matched = True
                            break
                    else:
                        if a in txt_lower:
                            matched = True
                            break

                if matched:
                    inner_btn = tog.locator("button").first
                    target_el = inner_btn if inner_btn.count() > 0 else tog
                    if _tab_is_active(target_el):
                        logger.info(f"Settings: '{clean_label}' already active")
                        return True
                    _robust_click(target_el)
                    deadline = time.time() + 2.0
                    while time.time() < deadline:
                        if _tab_is_active(target_el):
                            logger.info(f"Settings: selected '{clean_label}'")
                            return True
                        time.sleep(0.1)
                    logger.info(f"Settings: clicked '{clean_label}'")
                    return True
    except Exception:
        pass

    # 2. Radix role=tab fallback (legacy Flow UI)
    try:
        if exact:
            tab = menu.get_by_role("tab", name=clean_label, exact=True).first
        else:
            tab = menu.locator(f"[role='tab'][id$='trigger-{id_suffix}' i]").first
            if tab.count() == 0:
                tab = menu.get_by_role("tab", name=re.compile(re.escape(clean_label), re.IGNORECASE)).first

        if tab.count() > 0 and tab.is_visible(timeout=1000):
            if _tab_is_active(tab):
                return True
            _robust_click(tab)
            deadline = time.time() + 2.0
            while time.time() < deadline:
                if _tab_is_active(tab):
                    logger.info(f"Settings: selected '{clean_label}'")
                    return True
                time.sleep(0.1)
            return True
    except Exception:
        pass

    _dump_menu_state(page, logger)
    logger.warn(f"Settings toggle '{clean_label}' not found in menu")
    return False


def _select_model(menu, page, model_name, logger):
    """Pick generation model from dropdown inside the menu."""
    if not model_name:
        return True

    # Find model button inside menu
    model_btn = None
    for sel in [
        "button.mat-mdc-menu-trigger",
        "button:has(mat-icon:text-is('arrow_drop_down'))",
        "button:has(i:text-is('arrow_drop_down'))",
    ]:
        try:
            b = menu.locator(sel).first
            if b.is_visible(timeout=1000):
                model_btn = b
                break
        except Exception:
            continue

    if not model_btn:
        return True

    current = (model_btn.inner_text() or "").strip()
    req_tokens = set(re.findall(r'\w+', model_name.lower()))
    cur_tokens = set(re.findall(r'\w+', current.lower()))
    if req_tokens.issubset(cur_tokens):
        return True

    _robust_click(model_btn)
    time.sleep(0.3)

    # Click matching option in the dropdown panel
    clicked = False
    for opt_sel in [".mat-mdc-menu-panel button", "[role=menuitem]", "div[role='menu'] button"]:
        try:
            opts = page.locator(opt_sel)
            cnt = opts.count()
            for i in range(cnt):
                el = opts.nth(i)
                txt = (el.inner_text() or "").strip()
                if req_tokens.issubset(set(re.findall(r'\w+', txt.lower()))):
                    el.click()
                    logger.info(f"Settings: selected model '{txt}'")
                    clicked = True
                    break
            if clicked:
                break
        except Exception:
            continue

    if not clicked:
        try:
            item = page.get_by_role("menuitem", name=re.compile(re.escape(model_name), re.IGNORECASE)).first
            if item.is_visible(timeout=1500):
                item.click()
                clicked = True
        except Exception:
            pass

    time.sleep(0.2)
    return True


def configure_output(page, mode, config, logger, _retry=True):
    """Put Flow's prompt box into 'video' or 'image' generation mode."""
    logger.info(f"Configuring Flow output mode: {mode}")
    try:
        # Check current label first — maybe already in requested mode!
        current_label = (_settings_button(page).inner_text() or "").strip()
        is_video = bool(re.search(r"\bVideo\b", current_label))
        if is_video == (mode == "video") and mode != "video":
            logger.info(f"Flow already in {mode} mode ({current_label}) — skipping menu")
            return True

        menu = _open_settings_menu(page)
        if mode == "video":
            _select_tab(menu, page, "Video", "VIDEO", logger)
            time.sleep(0.2)
            aspect = getattr(config, "FLOW_VIDEO_ASPECT", "16:9")
            _select_tab(menu, page, aspect, _ASPECT_SUFFIX.get(aspect, "LANDSCAPE"), logger)
            count = getattr(config, "FLOW_VIDEO_COUNT", "1x")
            _select_tab(menu, page, count, None, logger, exact=True)
            _select_tab(menu, page, "720p", None, logger, exact=True)
            _select_model(menu, page, getattr(config, "FLOW_VIDEO_MODEL", "Omni Flash"), logger)
            duration = getattr(config, "FLOW_VIDEO_DURATION", "4s")
            _select_tab(menu, page, duration, None, logger, exact=True)
        else:
            # Image mode — Image tab, 16:9, model, x1, 1K
            _select_tab(menu, page, "Image", "IMAGE", logger)
            time.sleep(0.2)
            aspect = getattr(config, "FLOW_IMAGE_ASPECT", "16:9")
            _select_tab(menu, page, aspect, _ASPECT_SUFFIX.get(aspect, "LANDSCAPE"), logger)
            img_model = getattr(config, "FLOW_IMAGE_MODEL", "")
            if img_model:
                _select_model(menu, page, img_model, logger)
            count = getattr(config, "FLOW_IMAGE_COUNT", "x1")
            _select_tab(menu, page, count, None, logger, exact=True)
            res = getattr(config, "FLOW_IMAGE_DOWNLOAD_RES", "1K")
            if res:
                _select_tab(menu, page, res, None, logger, exact=True)

        _dismiss_menus(page)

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



def resolve_image_cfg(item: dict, episode_meta: dict, config) -> tuple:
    """Resolve (aspect, model, count, res) for a still image prompt.

    Priority chain (highest wins):
      1. Per-item fields on the parsed image item
      2. Episode-level metadata from the txt header
      3. config.py fallback

    Returns a 4-tuple ``(aspect, model, count, res)`` — used as the
    skip-if-unchanged key in ``configure_output_for_image``.
    """
    aspect = (
        item.get("image_aspect")
        or episode_meta.get("flow_image_aspect")
        or getattr(config, "FLOW_IMAGE_ASPECT", "16:9")
    )
    model = (
        item.get("image_model")
        or episode_meta.get("flow_image_model")
        or getattr(config, "FLOW_IMAGE_MODEL", "")
    )
    count = (
        item.get("image_count")
        or episode_meta.get("flow_image_count")
        or getattr(config, "FLOW_IMAGE_COUNT", "x1")
    )
    res = (
        item.get("image_res")
        or episode_meta.get("flow_image_download_res")
        or getattr(config, "FLOW_IMAGE_DOWNLOAD_RES", "1K")
    )

    # Normalise count string
    count_s = str(count).strip().lower()
    if count_s in ("1", "1x", "x1"):
        count = "x1"
    elif count_s in ("2", "2x", "x2"):
        count = "x2"
    elif count_s in ("4", "4x", "x4"):
        count = "x4"
    else:
        count = "x1"

    return str(aspect).strip(), str(model).strip(), count, str(res).strip()


def resolve_video_cfg(item: dict, episode_meta: dict, config) -> tuple:
    """Resolve (duration_str, aspect, model, count, quality) for a video clip.

    Priority chain (highest wins):
      1. Per-clip fields on the parsed image item  (CLIP_SECONDS / CLIP_ASPECT / CLIP_MODEL)
      2. Episode-level metadata from the txt file  (FLOW_VIDEO_DURATION / FLOW_VIDEO_ASPECT …)
      3. config.py fallback

    Quality is ALWAYS strictly '720p' across all clips.
    ``duration_str`` is the Flow tab label (e.g. "8s") — always a string even
    when the source value came from the numeric CLIP_SECONDS field.
    """
    def _dur_str(val):
        """Normalise any duration representation to the Flow tab label format."""
        if val is None:
            return None
        s = str(val).strip().lower()
        try:
            n = float(re.match(r"[\d.]+", s).group())
            return f"{int(n)}s" if n == int(n) else f"{n}s"
        except (AttributeError, ValueError):
            return str(val).strip()

    # 1. Per-clip
    clip_sec = item.get("clip_seconds")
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
        count = getattr(config, "FLOW_VIDEO_COUNT", "x1")
    count_s = str(count).strip().lower()
    if count_s in ("1", "1x", "x1"):
        count = "x1"
    elif count_s in ("2", "2x", "x2"):
        count = "x2"
    elif count_s in ("3", "3x", "x3"):
        count = "x3"
    elif count_s in ("4", "4x", "x4"):
        count = "x4"
    else:
        count = "x1"

    return dur_str, aspect, model, count, "720p"


def configure_output_for_item(page, item: dict, episode_meta: dict, config, logger,
                              current_cfg: tuple | None = None) -> tuple:
    """Configure Flow for a specific video clip, skipping the menu entirely when
    settings are unchanged from ``current_cfg`` or already match on the button face.
    Clip quality is always verified and set to 720p, count to x1, and duration as requested.
    """
    target = resolve_video_cfg(item, episode_meta, config)
    dur_str, aspect, model, count, quality = target

    # Check 1: In-memory cfg matches
    if current_cfg == target:
        logger.info(
            f"Flow video cfg unchanged ({dur_str} / {aspect} / {model} / {count} / {quality}) — skipping menu"
        )
        return target

    # Check 2: The visible button face already reflects all target settings, including 720p and x1!
    try:
        btn_label = (_settings_button(page).inner_text() or "").strip()
        has_video = bool(re.search(r"\bVideo\b", btn_label))
        has_dur = dur_str.lower() in btn_label.lower()
        aspect_token = "crop_16_9" if "16:9" in aspect else ("crop_9_16" if "9:16" in aspect else aspect)
        has_aspect = aspect in btn_label or aspect_token in btn_label
        has_count = "x1" in btn_label.lower() and not any(bad in btn_label.lower() for bad in ["x2", "x3", "x4"])
        has_quality = "720p" in btn_label.lower()

        if has_video and has_dur and has_aspect and has_count and has_quality:
            logger.info(
                f"Settings button face already shows {btn_label!r} "
                f"matching requested ({dur_str} / {aspect} / {count} / {quality}) — skipping menu"
            )
            return target
    except Exception:
        pass

    logger.info(
        f"Configuring Flow for clip {item.get('number')} "
        f"→ duration={dur_str}  aspect={aspect}  model={model}  count={count}  quality={quality}"
    )
    try:
        menu = _open_settings_menu(page)
        _select_tab(menu, page, "Video", "VIDEO", logger)
        time.sleep(0.15)
        _select_tab(menu, page, aspect, _ASPECT_SUFFIX.get(aspect, "LANDSCAPE"), logger)
        _select_tab(menu, page, count, None, logger, exact=True)
        _select_tab(menu, page, "720p", None, logger, exact=True)
        _select_model(menu, page, model, logger)
        _select_tab(menu, page, dur_str, None, logger, exact=True)
        _dismiss_menus(page)

        label = (_settings_button(page).inner_text() or "").strip()
        is_video_label = bool(re.search(r"\bVideo\b", label))
        if not is_video_label:
            raise Exception(
                f"Settings button reads {label!r} — expected Video mode after configure_output_for_item"
            )

        # Enforce that count is strictly x1 (prevent accidental x2 double-credit usage)
        if count == "x1" and any(bad in label.lower() for bad in ["x2", "x3", "x4"]):
            logger.warn(f"Settings button shows double count ({label!r}) — re-opening menu to force x1")
            menu = _open_settings_menu(page)
            _select_tab(menu, page, "x1", None, logger, exact=True)
            _dismiss_menus(page)
            label = (_settings_button(page).inner_text() or "").strip()

        # Enforce requested duration (e.g. 8s)
        if dur_str.lower() not in label.lower():
            logger.warn(f"Settings button reads {label!r} — expected {dur_str} — re-opening menu to force {dur_str}")
            menu = _open_settings_menu(page)
            _select_tab(menu, page, dur_str, None, logger, exact=True)
            _dismiss_menus(page)
            label = (_settings_button(page).inner_text() or "").strip()

        # Enforce 720p quality
        if "720p" not in label.lower():
            logger.warn(f"Settings button reads {label!r} — expected 720p — re-opening menu to force 720p")
            menu = _open_settings_menu(page)
            _select_tab(menu, page, "720p", None, logger, exact=True)
            _dismiss_menus(page)
            label = (_settings_button(page).inner_text() or "").strip()

        logger.success(f"Flow clip cfg applied: {label.replace(chr(10), ' ')}")
    except Exception as exc:
        _dismiss_menus(page)
        logger.warn(
            f"configure_output_for_item failed ({exc}) — retrying with generic configure_output"
        )
        configure_output(page, "video", config, logger)
    return target


def configure_output_for_image(page, item: dict, episode_meta: dict, config, logger,
                               current_cfg: tuple | None = None) -> tuple:
    """Configure Flow for a still image prompt: Image mode, 16:9, Nano banana 2, x1, 1K.

    Skips opening the settings menu when ``current_cfg`` already matches the
    resolved target — same skip-if-unchanged optimisation as
    ``configure_output_for_item`` for video clips. Returns the resolved
    ``(aspect, model, count, res)`` tuple so the caller can cache it.
    """
    target = resolve_image_cfg(item, episode_meta, config)
    aspect, model, count, res = target

    # Skip the menu entirely when nothing changed
    if current_cfg == target:
        logger.info(
            f"Flow image cfg unchanged ({aspect} / {model or 'default'} / {count} / {res}) — skipping menu"
        )
        return target

    # Quick check: does the settings button already reflect all three settings?
    try:
        btn_label = (_settings_button(page).inner_text() or "").strip()
        is_image = not bool(re.search(r"\bVideo\b", btn_label))
        has_aspect = aspect in btn_label or _ASPECT_SUFFIX.get(aspect, "") in btn_label
        has_count = count.lower() in btn_label.lower()
        has_res = res.lower() in btn_label.lower()
        if is_image and has_aspect and has_count and has_res:
            logger.info(
                f"Settings button face already shows {btn_label!r} "
                f"matching requested ({aspect} / {count} / {res}) \u2014 skipping menu"
            )
            return target
    except Exception:
        pass

    logger.info(
        f"Configuring Flow for image prompt {item.get('number')} "
        f"→ aspect={aspect}  model={model or 'default'}  count={count}  res={res}"
    )
    try:
        menu = _open_settings_menu(page)
        _select_tab(menu, page, "Image", "IMAGE", logger)
        time.sleep(0.2)
        _select_tab(menu, page, aspect, _ASPECT_SUFFIX.get(aspect, "LANDSCAPE"), logger)
        if model:
            _select_model(menu, page, model, logger)
        _select_tab(menu, page, count, None, logger, exact=True)
        if res:
            _select_tab(menu, page, res, None, logger, exact=True)
        _dismiss_menus(page)

        label = (_settings_button(page).inner_text() or "").strip()
        if bool(re.search(r"\bVideo\b", label)):
            raise Exception(
                f"Settings button reads {label!r} \u2014 expected Image mode after configure_output_for_image"
            )
        logger.success(f"Flow image cfg applied: {label.replace(chr(10), ' ')}")
    except Exception as exc:
        _dismiss_menus(page)
        logger.warn(
            f"configure_output_for_image failed ({exc}) \u2014 falling back to configure_output"
        )
        configure_output(page, "image", config, logger)
    return target


def check_credit_exhausted(page, logger=None) -> tuple[bool, str]:
    """Check whether Google Flow video credits are truly exhausted (not just 'running low').

    Returns (True, reason) ONLY if generation is blocked due to zero or insufficient credits.
    """
    # 1. Dismiss non-blocking informational banners (e.g. 'Dismiss credit banner')
    try:
        dismiss_btn = page.locator("button[aria-label*='Dismiss credit' i]").first
        if dismiss_btn.count() > 0 and dismiss_btn.is_visible(timeout=300):
            dismiss_btn.click()
            time.sleep(0.2)
    except Exception:
        pass

    # 2. Check for explicit insufficient credit warnings on the prompt box
    for sel in [
        "button.prompt-warning-button[aria-label*='insufficient' i]",
        "[aria-label*='Insufficient credits' i]",
        "[aria-label*='not enough credits' i]",
        "[aria-label*='0 credits' i]",
    ]:
        try:
            el = page.locator(sel).first
            if el.count() > 0 and el.is_visible(timeout=200):
                label = (el.get_attribute("aria-label") or el.inner_text() or "").strip()
                if "running low" not in label.lower():
                    reason = f"Credit exhaustion detected ({label})"
                    if logger:
                        logger.warn(f"[CREDIT CHECK] {reason}")
                    return True, reason
        except Exception:
            pass

    # 3. Check for blocking error banners explicitly stating zero/insufficient credits
    # (Exclude 'running low' notices which still allow generation)
    for phrase in [
        "insufficient credits",
        "not enough credits",
        "0 credits remaining",
        "out of credits",
        "you need at least 1 credit",
    ]:
        try:
            loc = page.locator(f"text=/{phrase}/i").first
            if loc.count() > 0 and loc.is_visible(timeout=150):
                txt = (loc.inner_text() or "").strip().lower()
                if "running low" not in txt and "dismiss" not in txt:
                    reason = f"Credit warning banner: '{phrase}'"
                    if logger:
                        logger.warn(f"[CREDIT CHECK] {reason}")
                    return True, reason
        except Exception:
            pass

    return False, ""


def _submit_button(page):
    """The arrow submit button = generate-icon-button or containing arrow_forward icon."""
    for sel in [
        "button.generate-icon-button",
        "button[aria-label='Start generation']",
        "button[aria-label*='generate' i]",
        "button[aria-label*='create' i]",
        "button:has(mat-icon:text-is('arrow_forward'))",
        "button:has(i:text-is('arrow_forward'))",
    ]:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=400):
                return btn
        except Exception:
            continue
    return page.locator("button.generate-icon-button, button:has(mat-icon:text-is('arrow_forward')), button:has(i:text-is('arrow_forward'))").last


def _click_submit(page, logger, is_video=False):
    """Click the arrow (Create) button once it is enabled."""
    btn = _submit_button(page)
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            disabled = (
                btn.is_disabled()
                or btn.get_attribute("disabled") is not None
                or btn.get_attribute("aria-disabled") == "true"
            )
            if not disabled:
                btn.scroll_into_view_if_needed(timeout=2000)
                btn.click()
                logger.info("Clicked the arrow (Create) submit button")
                return True
        except Exception:
            pass
        time.sleep(0.25)

    # If the button never enabled after typing, check if credits are truly exhausted
    if is_video:
        exhausted, reason = check_credit_exhausted(page, logger)
        if exhausted:
            raise CreditExhaustedException(f"Submit blocked by credit limit: {reason}")

    # Fallback: focus the prompt box first, then keyboard submit
    try:
        box = _find(page, _PROMPT_SELECTORS, timeout=2000)
        if box:
            box.click()
            time.sleep(0.15)
        page.keyboard.press("Control+Enter")
        time.sleep(0.15)
        page.keyboard.press("Enter")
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

    # Dismiss any non-blocking info banners
    try:
        dismiss_btn = page.locator("button[aria-label*='Dismiss credit' i]").first
        if dismiss_btn.count() > 0 and dismiss_btn.is_visible(timeout=300):
            dismiss_btn.click()
    except Exception:
        pass

    # focus + clear
    box.click()
    time.sleep(0.15)
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    time.sleep(0.2)

    prompt_text = (image_item.get("prompt") or "").strip()
    if image_item.get("master_style") or image_item.get("master_character_blocks"):
        from core.parser import enrich_prompt
        prompt_text = enrich_prompt(
            prompt=prompt_text,
            script=image_item.get("script", ""),
            dialogue=image_item.get("dialogue", ""),
            master_style=image_item.get("master_style", ""),
            character_blocks=image_item.get("master_character_blocks") or {},
            speaker=image_item.get("speaker", ""),
        )
    page.keyboard.insert_text(prompt_text)
    time.sleep(0.4)

    # If text wasn't inserted properly, try execCommand
    box_text = (box.inner_text() or "").strip()
    if not box_text:
        try:
            box.evaluate("""(el, text) => {
                el.focus();
                document.execCommand('selectAll', false, null);
                document.execCommand('delete', false, null);
                document.execCommand('insertText', false, text);
                el.dispatchEvent(new Event('input', {bubbles: true}));
            }""", prompt_text)
            time.sleep(0.3)
        except Exception:
            pass

    is_video = (image_item.get("media_type") == "video")
    if not _click_submit(page, logger, is_video=is_video):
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


def _wait_for_file_complete(path, poll_interval=1.0, stable_secs=3.0, timeout=300):
    """Block until ``path`` exists and its size hasn't changed for ``stable_secs``
    consecutive seconds — guarantees the OS has finished flushing the write before
    we rename/move. Returns True on success, False on timeout."""
    deadline = time.time() + timeout
    last_size = -1
    stable_since = None
    while time.time() < deadline:
        try:
            size = path.stat().st_size if path.exists() else -1
        except Exception:
            size = -1
        if size > 0:
            if size == last_size:
                if stable_since is None:
                    stable_since = time.time()
                elif time.time() - stable_since >= stable_secs:
                    return True
            else:
                stable_since = None
            last_size = size
        time.sleep(poll_interval)
    return False


def _is_stream_error(exc):
    """True when an exception is a TCP stream-read abort (wsarecv / connection
    aborted mid-download) — these are safe to retry by re-clicking the download.

    Checks both the exception message AND its full repr/chain so Playwright's
    nested error wrappers (playwright._impl._errors.Error) are caught correctly.
    """
    _STREAM_KEYWORDS = (
        "wsarecv", "stream reading error", "connection was aborted",
        "connection reset", "econnreset", "read tcp", "eof",
        "an established connection was aborted", "forcibly closed",
    )
    # Check direct message and repr (catches nested Playwright error wrappers)
    for text in (str(exc), repr(exc)):
        lower = text.lower()
        if any(k in lower for k in _STREAM_KEYWORDS):
            return True
    # Walk the exception chain (__cause__ / __context__)
    seen = set()
    chain = exc.__cause__ or exc.__context__
    while chain and id(chain) not in seen:
        seen.add(id(chain))
        for text in (str(chain), repr(chain)):
            lower = text.lower()
            if any(k in lower for k in _STREAM_KEYWORDS):
                return True
        chain = chain.__cause__ or chain.__context__
    return False


def download_image(page, tile, target, config, logger, download_timeout_ms=180000):
    """Download the generated still image via Flow context menu -> Download -> 1K.

    The timeout is intentionally generous (3 min default) because the file
    transfer over a slow connection can take longer than the generation itself.
    Stream-read errors (wsarecv / TCP abort) are caught and retried up to
    MAX_DOWNLOAD_ATTEMPTS times so a brief network hiccup doesn't lose the file.
    """
    _dismiss_menus(page)
    MAX_DOWNLOAD_ATTEMPTS = 3

    # 1. Identify the actual <img> element
    img_target = tile
    try:
        tag = tile.evaluate("e => e.tagName.toLowerCase()")
        if tag != "img":
            cand_img = tile.locator("img.image, img[src*='/asb/']").first
            if cand_img.count() > 0:
                img_target = cand_img
    except Exception:
        pass

    # 2. Extract direct image URL as guaranteed fallback
    direct_url = None
    try:
        direct_url = tile.evaluate("""el => {
            const findSrc = node => {
                if (!node) return null;
                if (node.tagName.toLowerCase() === 'img') {
                    return node.currentSrc || node.src || node.getAttribute('data-src') || node.getAttribute('src');
                }
                const img = node.querySelector('img');
                if (img) return img.currentSrc || img.src || img.getAttribute('data-src') || img.getAttribute('src');
                return node.getAttribute('data-src') || node.getAttribute('src');
            };
            const s = findSrc(el);
            if (s && s.startsWith('http')) return s;
            return null;
        }""")
    except Exception:
        pass

    # 3. Hardware right-click at the center of the image element
    menu_opened = False
    try:
        img_target.scroll_into_view_if_needed(timeout=2000)
        time.sleep(0.3)
        box = img_target.bounding_box()
        if box:
            cx = box["x"] + box["width"] / 2
            cy = box["y"] + box["height"] / 2
            logger.info(f"Right-clicking image at center ({int(cx)}, {int(cy)})...")
            page.mouse.move(cx, cy)
            time.sleep(0.2)
            page.mouse.click(cx, cy, button="right")
            time.sleep(1.0)

            dl_item = page.locator("span:text-is('Download'), button:has-text('Download'), flow-menu-item:has-text('Download'), [role=menuitem]:has-text('Download')").first
            if dl_item.count() > 0 and dl_item.is_visible(timeout=3000):
                menu_opened = True
    except Exception as exc:
        logger.warn(f"Right-click exception: {exc}")

    tmp_target = target.with_suffix(".tmp_download")
    download_success = False

    # 4. If menu opened, hover Download row, then click 1K to download.
    #    Retry the entire save_as on stream-read errors (wsarecv / TCP abort).
    if menu_opened:
        for dl_attempt in range(1, MAX_DOWNLOAD_ATTEMPTS + 1):
            try:
                if dl_attempt > 1:
                    logger.warn(f"Image download retry {dl_attempt}/{MAX_DOWNLOAD_ATTEMPTS} — re-opening context menu")
                    _dismiss_menus(page)
                    time.sleep(0.5)
                    box = img_target.bounding_box()
                    if box:
                        cx = box["x"] + box["width"] / 2
                        cy = box["y"] + box["height"] / 2
                        page.mouse.click(cx, cy, button="right")
                        time.sleep(1.0)

                dl_item = page.locator("span:text-is('Download'), button:has-text('Download'), flow-menu-item:has-text('Download')").first
                dl_item.hover()
                time.sleep(0.8)

                k1_el = page.locator("flow-menu-item:has-text('1K'), flow-menu-item:has-text('Original size'), button:has-text('1K'), span:text-is('1K')").first
                k1_el.wait_for(state="visible", timeout=4000)
                logger.info(f"Submenu '1K' located — triggering download (attempt {dl_attempt})")

                if tmp_target.exists():
                    tmp_target.unlink(missing_ok=True)

                with page.expect_download(timeout=download_timeout_ms) as dl_info:
                    k1_el.click(force=True)

                download = dl_info.value
                logger.info("Download started — waiting for file to complete streaming...")
                download.save_as(str(tmp_target))

                # Wait until the file size stabilises (OS flush complete)
                if not _wait_for_file_complete(tmp_target, timeout=download_timeout_ms // 1000):
                    raise Exception("Timed out waiting for image file to finish writing")

                if tmp_target.exists() and tmp_target.stat().st_size > 0:
                    tmp_target.replace(target)
                    download_success = True
                    break
                raise Exception("Saved image is 0 bytes")
            except Exception as dl_err:
                if _is_stream_error(dl_err) and dl_attempt < MAX_DOWNLOAD_ATTEMPTS:
                    logger.warn(f"Stream read error on image download (attempt {dl_attempt}): {dl_err} — will retry")
                    time.sleep(2)
                    continue
                logger.warn(f"Context menu download attempt {dl_attempt}: {dl_err}")
                break

    # 5. Guaranteed safety fallback: Direct HTTP fetch from image URL
    if not download_success:
        if not direct_url and not page.is_closed():
            try:
                direct_url = page.evaluate("""() => {
                    const el = document.querySelector('[data-target-download-tile="true"]') || document.querySelector('img.image') || document.querySelector('img[src*="/asb/"]');
                    if (!el) return null;
                    const img = el.tagName.toLowerCase() === 'img' ? el : el.querySelector('img');
                    return img ? (img.currentSrc || img.src) : null;
                }""")
            except Exception:
                pass

        if direct_url and not page.is_closed():
            try:
                logger.info("Attempting direct HTTP download from image source...")
                resp = page.request.get(direct_url, timeout=download_timeout_ms)
                if resp.status == 200 and len(resp.body()) > 0:
                    tmp_target.write_bytes(resp.body())
                    tmp_target.replace(target)
                    download_success = True
                    logger.success(f"Direct HTTP download succeeded: {target.name} ({target.stat().st_size:,} bytes)")
            except Exception as req_err:
                logger.warn(f"Direct HTTP download fallback failed: {req_err}")

    if tmp_target.exists():
        tmp_target.unlink(missing_ok=True)
    _dismiss_menus(page)

    if not target.exists() or target.stat().st_size == 0:
        if target.exists():
            target.unlink(missing_ok=True)
        raise Exception("Downloaded image is 0 bytes or missing after all download strategies")

    logger.success(f"Downloaded image: {target.name} ({target.stat().st_size:,} bytes)")
    return target


def _tile_media_ids(page, media="image"):
    """Ordered unique media-ids of every generated tile of the given kind.

    In Flow:
    - Videos are rendered as <img> thumbnail cards (with play button overlay),
      having alt='Generated video thumbnail' or src containing 'flow.google.com/asb'
      or 'flow-content.google'.
    - Images are rendered as <img> cards with alt='Generated image' or
      'Tile displaying a user\'s image' or src containing 'flow-content.google'.
    """
    extract_js = (
        "function extractId(src) {"
        "    if (!src) return null;"
        "    if (src.includes('/icons/') || src.includes('/avatars/') || src.includes('favicon') || src.includes('.svg')) return null;"
        "    const byName = src.match(/[?&]name=([^&]+)/);"
        "    if (byName) return byName[1];"
        "    const byAsb = src.match(/\\/asb\\/([a-zA-Z0-9_-]+)/);"
        "    if (byAsb) return byAsb[1];"
        "    const byPath = src.match(/\\/(?:image|video)\\/([a-f0-9-]{36})/);"
        "    if (byPath) return byPath[1];"
        "    const byMedia = src.match(/media\\/([a-zA-Z0-9_-]+)/);"
        "    if (byMedia) return byMedia[1];"
        "    if (src.length > 20) return src.split('?')[0];"
        "    return src;"
        "}"
    )

    if media == "video":
        js = (
            "() => {"
            + extract_js
            + "const els = [...document.querySelectorAll("
            + "    \"img[alt='Generated video thumbnail'], \" +"
            + "    \"img[src*='flow.google.com/asb'], \" +"
            + "    \"img[src*='flow-content'], \" +"
            + "    \"img[src*='flow.google'], \" +"
            + "    \"img[alt*='video' i], img[alt*='clip' i], \" +"
            + "    \"video, video source, [data-media-id]\""
            + ")];"
            + "return els.map(e => {"
            + "    const src = e.src || e.getAttribute('data-src') || e.getAttribute('poster') || e.currentSrc || e.getAttribute('data-media-id') || '';"
            + "    return extractId(src);"
            + "}).filter(Boolean);"
            + "}"
        )
    else:
        js = (
            "() => {"
            + extract_js
            + "const imgs = [...document.querySelectorAll("
            + "    \"img.image, img[src*='/asb/'], img[alt*='image' i], img[alt*='Tile' i], img[src*='flow-content'], img[src*='flow.google'], img[src*='name=']\""
            + ")];"
            + "return imgs.map(im => {"
            + "    const src = im.src || im.getAttribute('data-src') || '';"
            + "    return extractId(src);"
            + "}).filter(Boolean);"
            + "}"
        )

    try:
        return page.evaluate(js)
    except Exception:
        return []


def _wait_for_new_media(page, before_ids, config, logger, media="image"):
    """Wait until a generated tile with a NEW media-id appears; return that id.

    Robust against Flow's lazy-loaded grid: we identify the tile by its unique
    media-id (from the tile's src), not by position. Videos get a longer
    timeout (config.VIDEO_TIMEOUT) than images (config.IMAGE_TIMEOUT).
    """
    timeout = config.VIDEO_TIMEOUT if media == "video" else config.IMAGE_TIMEOUT
    submit_time = time.time()
    deadline = submit_time + timeout

    initial_before_ids = set(before_ids)
    initial_count = len(initial_before_ids)

    while time.time() < deadline:
        time.sleep(1.5)
        elapsed = time.time() - submit_time
        current_ids = _tile_media_ids(page, media)

        # 1. Primary check: any media id not seen before submission
        new = [m for m in current_ids if m and m not in initial_before_ids]
        if new:
            logger.success(f"New {media} appeared ({int(elapsed)}s)")
            return new[0]

        # 2. Secondary check: gallery tile count increased
        if len(current_ids) > initial_count and current_ids:
            for cand in current_ids:
                if cand not in initial_before_ids:
                    logger.success(f"New {media} appeared ({int(elapsed)}s)")
                    return cand
            # Newest item is at the beginning of the gallery in Flow
            logger.success(f"New {media} appeared at gallery top ({int(elapsed)}s)")
            return current_ids[0]

        # 3. Early detection for generation failure banners/cards
        try:
            err_el = page.locator("text=/unusual activity/i, text=/generation failed/i").first
            if err_el.count() > 0 and err_el.is_visible():
                err_text = err_el.inner_text()
                raise Exception(f"Flow generation error: {err_text.strip()[:100]}")
        except Exception as err_check_exc:
            if "Flow generation error" in str(err_check_exc):
                raise

        logger.info(f"...generating ({int(deadline - time.time())}s left)")
    raise Exception(f"No new {media} appeared within {timeout}s")


def download_video(page, tile, target, config, logger, download_timeout_ms=360000):
    """Right-click the video tile -> Download; save the mp4 at the configured resolution.

    Timeout is 6 minutes by default — large video files on a slow connection can
    take much longer than their generation time to transfer. Stream-read errors
    (wsarecv / TCP abort) are caught and retried: the context menu is re-opened
    and the download restarted from scratch up to MAX_DOWNLOAD_ATTEMPTS times.
    """
    _dismiss_menus(page)
    MAX_DOWNLOAD_ATTEMPTS = 3
    suggested = ""

    # 1. Never right-click a raw <video> element directly (causes Chromium GPU/pipeline crashes)
    try:
        tag = tile.evaluate("e => e.tagName.toLowerCase()")
        if tag == "video":
            parent = tile.locator("xpath=ancestor::div[1]")
            if parent.count() > 0 and parent.is_visible():
                tile = parent
    except Exception:
        pass

    # 2. Extract direct video URL if present on/near the tile as a robust fallback
    direct_url = None
    try:
        direct_url = tile.evaluate("""el => {
            const vid = el.tagName.toLowerCase() === 'video' ? el : el.querySelector('video');
            if (vid && vid.src && vid.src.startsWith('http')) return vid.src;
            if (vid && vid.currentSrc && vid.currentSrc.startsWith('http')) return vid.currentSrc;
            const srcEl = el.querySelector('source');
            if (srcEl && srcEl.src && srcEl.src.startsWith('http')) return srcEl.src;
            return null;
        }""")
    except Exception:
        pass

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
            try:
                el.dispatch_event("contextmenu")
            except Exception:
                pass

    res = getattr(config, "FLOW_VIDEO_DOWNLOAD_RES", "720p") or "720p"
    tmp_target = target.with_suffix(".tmp_download")
    download_success = False

    # ── Main download loop: retry on TCP stream errors ────────────────────────
    for dl_attempt in range(1, MAX_DOWNLOAD_ATTEMPTS + 1):
        if dl_attempt > 1:
            logger.warn(f"Video download retry {dl_attempt}/{MAX_DOWNLOAD_ATTEMPTS} — re-opening context menu")
            _dismiss_menus(page)
            time.sleep(1.5)

        # Open context menu
        _context_click(tile)
        dl_item = page.locator("[role=menuitem]:has-text('Download'), button:has-text('Download')").first
        try:
            dl_item.wait_for(state="visible", timeout=6000)
        except Exception:
            _context_click(tile)
            dl_item.wait_for(state="visible", timeout=6000)

        # Hover Download to open the quality submenu
        dl_item.hover()
        time.sleep(0.4)

        option = page.locator("[role=menuitem]").filter(
            has_text=re.compile(r"^\s*" + re.escape(res), re.IGNORECASE)
        ).filter(
            has_not_text=re.compile(r"\bUpgrade\b", re.IGNORECASE)
        ).first

        has_submenu = False
        try:
            option.wait_for(state="visible", timeout=2500)
            has_submenu = True
        except Exception:
            dl_item.hover()
            time.sleep(0.4)
            try:
                option.wait_for(state="visible", timeout=2000)
                has_submenu = True
            except Exception:
                orig_opt = page.locator("[role=menuitem]:has-text('Original')").first
                if orig_opt.count() > 0 and orig_opt.is_visible():
                    option = orig_opt
                    has_submenu = True

        if tmp_target.exists():
            tmp_target.unlink(missing_ok=True)

        try:
            with page.expect_download(timeout=download_timeout_ms) as dl_info:
                if has_submenu:
                    option.click()
                else:
                    dl_item.click()

            download = dl_info.value
            suggested = download.suggested_filename or ""
            logger.info(f"Video download started — waiting for file to finish streaming (attempt {dl_attempt})...")

            download.save_as(str(tmp_target))

            # Poll until file size stabilises — guarantees the OS has flushed all bytes
            # before we rename, even on slow connections where save_as() returns early.
            if not _wait_for_file_complete(tmp_target, timeout=download_timeout_ms // 1000):
                raise Exception("Timed out waiting for video file to finish writing")

            if tmp_target.exists() and tmp_target.stat().st_size > 0:
                tmp_target.replace(target)
                download_success = True
                break
            raise Exception("Saved video is 0 bytes")

        except Exception as dl_err:
            if _is_stream_error(dl_err) and dl_attempt < MAX_DOWNLOAD_ATTEMPTS:
                logger.warn(
                    f"Stream read error on video download (attempt {dl_attempt}): {dl_err}\n"
                    f"  → Will retry download from scratch ({dl_attempt + 1}/{MAX_DOWNLOAD_ATTEMPTS})"
                )
                if tmp_target.exists():
                    tmp_target.unlink(missing_ok=True)
                time.sleep(2)
                continue

            # Non-stream error, or final attempt — try direct HTTP fallback
            logger.warn(f"Standard video download error (attempt {dl_attempt}): {dl_err}")
            if direct_url and not page.is_closed():
                try:
                    logger.info("Attempting direct HTTP download from video source URL...")
                    resp = page.request.get(direct_url, timeout=download_timeout_ms)
                    if resp.status == 200 and len(resp.body()) > 0:
                        tmp_target.write_bytes(resp.body())
                        if _wait_for_file_complete(tmp_target, timeout=60):
                            tmp_target.replace(target)
                            download_success = True
                            logger.success(f"Direct HTTP download succeeded: {target.name} ({target.stat().st_size:,} bytes)")
                            break
                except Exception as req_err:
                    logger.warn(f"Direct HTTP fallback also failed: {req_err}")

            if not download_success and dl_attempt == MAX_DOWNLOAD_ATTEMPTS:
                if tmp_target.exists():
                    tmp_target.unlink(missing_ok=True)
                if target.exists() and target.stat().st_size == 0:
                    target.unlink(missing_ok=True)
                raise Exception(
                    f"Video download failed after {MAX_DOWNLOAD_ATTEMPTS} attempts. "
                    f"Last error: {dl_err}"
                )

    finally_cleanup = True
    try:
        if tmp_target.exists():
            tmp_target.unlink(missing_ok=True)
    except Exception:
        pass

    try:
        _dismiss_menus(page)
    except Exception:
        pass

    if not target.exists() or target.stat().st_size == 0:
        if target.exists():
            target.unlink(missing_ok=True)
        raise Exception("Downloaded video is 0 bytes or missing")
    if suggested and not suggested.lower().endswith(target.suffix.lower()):
        logger.warn(f"Flow suggested {suggested!r}; saved as {target.name}")
    logger.success(f"Downloaded video: {target.name} ({target.stat().st_size:,} bytes)")
    # Give the page a moment to settle before the next action
    time.sleep(3)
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
    if not force and target.exists() and target.stat().st_size > 0:
        logger.info(f"Already done, skipping: {target.name}")
        return target

    media = "video" if image_item.get("media_type") == "video" else "image"

    # 1. Snapshot existing media-ids, submit, wait for the NEW one
    before_ids = set(_tile_media_ids(page, media))
    if media == "video":
        before_ids |= set(_tile_media_ids(page, "image"))
    else:
        before_ids |= set(_tile_media_ids(page, "video"))
    # Always include all previously downloaded media IDs so a past clip / image
    # is NEVER detected as new!
    if progress and hasattr(progress, "data"):
        before_ids |= set(progress.data.get("downloaded_media", []))

    submit_one(page, image_item, config, logger)
    new_id = _wait_for_new_media(page, before_ids, config, logger, media)
    time.sleep(1)  # let it settle at full resolution

    # 2. Download exactly that tile (always right-click the FIRST video clip in the gallery)
    if media == "video":
        clean_id = re.sub(r"[^\w-]", "", new_id) if new_id else ""
        tile = None
        find_deadline = time.time() + 10.0

        while time.time() < find_deadline and not tile:
            try:
                # 1. In JS, locate the very first video clip card in the gallery grid and scroll it into view
                res = page.evaluate("""clean_id => {
                    document.querySelectorAll('[data-target-download-tile]').forEach(e => e.removeAttribute('data-target-download-tile'));

                    const sel = [
                        "div:has(> img[alt='Generated video thumbnail'])",
                        "div:has(> img[src*='flow.google.com/asb'])",
                        "div:has(> img[src*='flow-content'])",
                        "div:has(> img[alt*='video' i])",
                        "div:has(> video)",
                        "img[alt='Generated video thumbnail']",
                        "img[src*='flow.google.com/asb']",
                        "img[src*='flow-content']",
                        "img[alt*='video' i]",
                        "video"
                    ].join(', ');

                    const cards = [...document.querySelectorAll(sel)];
                    if (cards.length === 0) return { found: false };

                    // Default to the first clip in the gallery (newest generated clip)
                    let target = cards[0];

                    // If clean_id is present and matches a specific card, use it
                    if (clean_id) {
                        for (const c of cards) {
                            const s = (c.src || '') + ' ' + (c.getAttribute('data-src') || '') + ' ' + (c.getAttribute('poster') || '') + ' ' + (c.innerHTML || '');
                            if (s.includes(clean_id)) {
                                target = c;
                                break;
                            }
                        }
                    }

                    // Pick safe container for right-clicking
                    if (['video', 'img', 'source'].includes(target.tagName.toLowerCase())) {
                        target = target.closest('div') || target;
                    }

                    target.setAttribute('data-target-download-tile', 'true');
                    target.scrollIntoView({ behavior: 'instant', block: 'center' });
                    return { found: true };
                }""", clean_id)

                if res and res.get("found"):
                    cand = page.locator("[data-target-download-tile='true']").first
                    cand.wait_for(state="attached", timeout=3000)
                    tile = cand
                    logger.info("Video tile located: first clip in gallery selected and scrolled into view")
                    break
            except Exception:
                pass

            # 2. Direct Playwright locator: explicitly take the .first video card in the gallery
            if not tile:
                for sel in [
                    "div:has(> img[alt='Generated video thumbnail'])",
                    "div:has(> img[src*='flow.google.com/asb'])",
                    "div:has(> img[src*='flow-content'])",
                    "div:has(> video)",
                    "img[alt='Generated video thumbnail']",
                    "img[src*='flow.google.com/asb']",
                    "img[src*='flow-content']",
                    "img[alt*='video' i]",
                ]:
                    try:
                        cand = page.locator(sel).first
                        if cand.count() > 0:
                            cand.scroll_into_view_if_needed(timeout=2000)
                            cand.wait_for(state="attached", timeout=2000)
                            tile = cand
                            logger.info(f"Video tile located via first clip selector ({sel[:40]})")
                            break
                    except Exception:
                        pass

            time.sleep(0.5)

        if not tile:
            raise Exception("No video clip found in gallery to download")

        download_video(page, tile, target, config, logger)
    else:
        clean_id = re.sub(r"[^\w-]", "", new_id) if new_id else ""
        tile = None
        find_deadline = time.time() + 10.0

        while time.time() < find_deadline and not tile:
            try:
                # 1. In JS, locate the very first image card in the gallery grid and scroll it into view
                res = page.evaluate("""clean_id => {
                    document.querySelectorAll('[data-target-download-tile]').forEach(e => e.removeAttribute('data-target-download-tile'));

                    const sel = [
                        "img.image",
                        "img[src*='/asb/']",
                        "img[alt*='image' i]",
                        "img[alt*='Tile' i]",
                        "div:has(> img[src*='/asb/'])",
                        "div:has(> img.image)",
                        "div:has(> img[alt*='image' i])",
                        "div:has(> img[src*='flow-content'])",
                        "img[src*='flow-content']"
                    ].join(', ');

                    const cards = [...document.querySelectorAll(sel)];
                    if (cards.length === 0) return { found: false };

                    // Default to the first image in the gallery (newest generated image)
                    let target = cards[0];

                    // If clean_id is present and matches a specific card, use it
                    if (clean_id) {
                        for (const c of cards) {
                            const s = (c.src || '') + ' ' + (c.getAttribute('data-src') || '') + ' ' + (c.innerHTML || '');
                            if (s.includes(clean_id)) {
                                target = c;
                                break;
                            }
                        }
                    }

                    // Ensure we target the actual img element for precise right-clicking
                    const actualImg = target.tagName.toLowerCase() === 'img' ? target : (target.querySelector('img') || target);
                    actualImg.setAttribute('data-target-download-tile', 'true');
                    actualImg.scrollIntoView({ behavior: 'instant', block: 'center' });
                    return { found: true };
                }""", clean_id)

                if res and res.get("found"):
                    cand = page.locator("[data-target-download-tile='true']").first
                    cand.wait_for(state="attached", timeout=3000)
                    tile = cand
                    logger.info("Image tile located: first image in gallery selected and scrolled into view")
                    break
            except Exception:
                pass

            # 2. Direct Playwright locator: explicitly take the .first image card in the gallery
            if not tile:
                for sel in [
                    f"img[src*='{new_id}']" if new_id else "",
                    "img[src*='/asb/']",
                    "img.image",
                    "div:has(> img[src*='/asb/'])",
                    "div:has(> img.image)",
                    "img[alt*='image' i]",
                    "img[alt*='Tile' i]",
                    "img[src*='flow-content']",
                ]:
                    if not sel:
                        continue
                    try:
                        cand = page.locator(sel).first
                        if cand.count() > 0:
                            cand.scroll_into_view_if_needed(timeout=2000)
                            cand.wait_for(state="attached", timeout=2000)
                            tile = cand
                            logger.info(f"Image tile located via selector ({sel[:40]})")
                            break
                    except Exception:
                        pass

            time.sleep(0.5)

        if not tile:
            raise Exception("No image found in gallery to download")

        download_image(page, tile, target, config, logger)

    # 2b. Guard against the download mix-up that produced wrong/duplicate images:
    #     a byte-identical copy of another image means the wrong tile was saved.
    dup = _duplicate_of(target, image_dir)
    if dup:
        target.unlink()
        raise Exception(f"Downloaded {media} is identical to {dup} — wrong tile saved; retrying")

    # 3. Record progress (image + media id, so re-runs never duplicate)
    if progress:
        if new_id:
            progress.mark_media_downloaded(new_id)
        img_id = image_item.get("id") or f"img_{image_item.get('number', '0')}"
        progress.mark_image_done(img_id)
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
