"""Google Flow prompt automation via Playwright.

Drives a real Chrome window (its own profile, so your login persists). For each
prompt it focuses the prompt box, pastes the prompt, and clicks the arrow
(Create) submit button. It does NOT download — Flow keeps every generated image
in your library. Just fires each prompt with a short delay between them.
"""
import hashlib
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


def launch(config, logger):
    """Start the automation browser with a persistent profile (real Chrome)."""
    profile = Path(config.FLOW_PROFILE_DIR)
    profile.mkdir(parents=True, exist_ok=True)

    logger.info("Launching Flow automation browser (real Chrome, anti-detection)...")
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
    page.goto(config.GOOGLE_FLOW_URL, timeout=60000)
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
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        time.sleep(0.2)
    try:
        page.mouse.move(8, 8)  # move pointer away from any hover target
    except Exception:
        pass
    time.sleep(0.3)


def download_image(page, img, target, config, logger):
    """Right-click the image -> Download -> chosen resolution; save the file.

    Self-contained: clears any prior menu state first and waits for each menu
    level to actually appear, so it works reliably across many images in a row.
    """
    res = config.FLOW_DOWNLOAD_RES  # e.g. "1K"

    # 1. Clean slate, then right-click the image
    _dismiss_menus(page)
    img.scroll_into_view_if_needed(timeout=4000)
    img.hover()
    time.sleep(0.3)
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
    time.sleep(0.6)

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
    time.sleep(0.3)
    with page.expect_download(timeout=90000) as dl_info:
        option.click()
    download = dl_info.value
    download.save_as(str(target))

    _dismiss_menus(page)

    if target.stat().st_size == 0:
        target.unlink()
        raise Exception("Downloaded file is 0 bytes")
    logger.success(f"Downloaded {res}: {target.name} ({target.stat().st_size:,} bytes)")
    return target


def _tile_media_ids(page):
    """Ordered unique media-ids of every generated image tile on the page."""
    try:
        return page.evaluate(
            """() => [...document.querySelectorAll("img[alt='Generated image']")].map(im => {
                const m = (im.src || '').match(/[?&]name=([^&]+)/);
                return m ? m[1] : im.src;
            })"""
        )
    except Exception:
        return []


def _wait_for_new_media(page, before_ids, config, logger):
    """Wait until a generated image with a NEW media-id appears; return that id.

    Robust against Flow's lazy-loaded grid: we identify the image by its unique
    media-id (from the tile's src), not by position.
    """
    deadline = time.time() + config.IMAGE_TIMEOUT
    while time.time() < deadline:
        time.sleep(3)
        new = [m for m in _tile_media_ids(page) if m and m not in before_ids]
        if new:
            logger.success("New image appeared")
            return new[0]
        logger.info(f"...generating ({int(deadline - time.time())}s left)")
    raise Exception(f"No new image appeared within {config.IMAGE_TIMEOUT}s")


def target_path(image_item, image_dir):
    """Canonical on-disk path for a generated image."""
    ts_clean = image_item["timestamp"].replace(":", "-")
    return Path(image_dir) / f"{image_item['number']}_{ts_clean}.png"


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

    # 1. Snapshot existing media-ids, submit, wait for the NEW one
    before_ids = set(_tile_media_ids(page))
    submit_one(page, image_item, config, logger)
    new_id = _wait_for_new_media(page, before_ids, config, logger)
    time.sleep(2)  # let it settle at full resolution

    # 2. Download exactly that tile (located by its unique media-id)
    tile = page.locator(f"img[src*='{new_id}']").first
    tile.wait_for(state="visible", timeout=8000)
    download_image(page, tile, target, config, logger)

    # 2b. Guard against the download mix-up that produced wrong/duplicate images:
    #     a byte-identical copy of another image means the wrong tile was saved.
    dup = _duplicate_of(target, image_dir)
    if dup:
        target.unlink()
        raise Exception(f"Downloaded image is identical to {dup} — wrong tile saved; retrying")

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
        if p.name == Path(target).name or p.suffix.lower() not in (".png", ".jpeg", ".jpg"):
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
