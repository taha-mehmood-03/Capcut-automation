"""image_node, image_verify_node, image_retry_node
Playwright -> Google Flow browser automation, single browser instance
(the primary, already logged-in profile).
"""

from __future__ import annotations

import time
from pathlib import Path

import config
from agents.state import AgentState
from core import flow
from core.logger import AgentLogger as Logger
from core.progress import ProgressTracker, content_hash


def _missing(images: list[dict], image_dir: Path) -> list[dict]:
    return [
        item for item in images
        if not (
            flow.target_path(item, image_dir).exists()
            and flow.target_path(item, image_dir).stat().st_size > 0
        )
    ]


def _is_image_done(image_item: dict, image_dir: Path, progress: ProgressTracker) -> bool:
    target = flow.target_path(image_item, image_dir)
    return (target.exists() and target.stat().st_size > 0) or progress.is_image_done(image_item["id"])


def _split_by_media(items: list[dict]) -> tuple[list[dict], list[dict]]:
    """(videos, stills) — video prompts come from [VIDEO_START] blocks."""
    videos = [i for i in items if i.get("media_type") == "video"]
    stills = [i for i in items if i.get("media_type") != "video"]
    return videos, stills


class _FlowSession:
    """One live Flow browser, rotatable across the logged-in account profiles.

    Video generation costs credits; when a clip fails on the current account
    (commonly: credits exhausted) ``rotate()`` closes the browser and reopens
    Flow on the next profile in config.FLOW_PROFILE_DIRS.

    Starts from the LAST profile in the list (bottom of FLOW_PROFILE_DIRS) and
    rotates forward (with wrap-around), so the primary browser_profile is used
    last rather than first — preserving it as a credit reserve."""

    def __init__(self, logger):
        self.logger = logger
        self.profiles = flow.profile_dirs(config)
        # Start from the bottom of FLOW_PROFILE_DIRS, not the top.
        self.idx = max(0, len(self.profiles) - 1)
        self.pw = self.ctx = self.page = None
        self.mode = None       # last configured output mode ("video" / "image")
        self.video_cfg = None  # last resolved (duration, aspect, model, count) tuple

    def start(self):
        profile = self.profiles[self.idx]
        self.pw, self.ctx, self.page = flow.launch(config, self.logger, profile_dir=profile)
        flow.ensure_ready(self.page, config, self.logger)
        self.mode = None
        self.video_cfg = None  # new browser — settings unknown, must re-apply

    def set_mode(self, mode: str):
        """Switch between 'image' and 'video' mode using global config defaults."""
        if self.mode != mode:
            flow.configure_output(self.page, mode, config, self.logger)
            self.mode = mode
            if mode != "video":
                self.video_cfg = None  # leaving video mode; forget clip cfg

    def set_mode_for_item(self, item: dict, episode_meta: dict):
        """Configure Flow for a specific video clip using per-item settings.

        Resolves duration/aspect/model/count via the 3-level priority chain
        (per-clip → episode meta → config.py) and skips the settings menu
        when the target matches the currently applied configuration."""
        new_cfg = flow.configure_output_for_item(
            self.page, item, episode_meta, config, self.logger,
            current_cfg=self.video_cfg,
        )
        self.mode = "video"
        self.video_cfg = new_cfg

    def rotate(self, item: dict | None = None, episode_meta: dict | None = None):
        """Switch to the next account profile (wraps around); restore mode."""
        self.close()
        self.idx = (self.idx + 1) % len(self.profiles)
        self.logger.warn(f"Rotating to Flow profile '{self.profiles[self.idx].name}' "
                         f"(previous account may be out of credits)")
        self.start()
        # Re-apply video settings on the new browser if a clip item is supplied
        if item is not None and episode_meta is not None:
            self.set_mode_for_item(item, episode_meta)

    def close(self):
        if self.pw:
            flow.close(self.pw, self.ctx, self.logger)
            self.pw = self.ctx = self.page = None
            self.mode = None
            self.video_cfg = None


def _generate_video_with_rotation(session: _FlowSession, item: dict,
                                   episode_meta: dict, image_dir: Path,
                                   progress: ProgressTracker, logger,
                                   force=False) -> bool:
    """Try one video clip on the current account; on failure retry it on each
    remaining profile (one full cycle max). Returns True when the clip landed.

    Per-clip Flow settings (duration/aspect/model) are resolved from
    ``episode_meta`` and the item's own fields, then applied only when they
    differ from the current browser session state."""
    for attempt in range(len(session.profiles)):
        try:
            session.set_mode_for_item(item, episode_meta)
            flow.generate_and_download_one(
                session.page, item, image_dir, progress, config, logger, force=force
            )
            return True
        except Exception as exc:
            logger.error(f"Video prompt {item['number']} failed on profile "
                         f"'{session.profiles[session.idx].name}': {exc}")
            if attempt < len(session.profiles) - 1:
                try:
                    session.rotate(item=item, episode_meta=episode_meta)
                except Exception as rexc:
                    logger.error(f"Profile rotation failed: {rexc}")
                    return False
    return False


# ── Nodes ─────────────────────────────────────────────────────────────────────

def image_node(state: AgentState) -> dict:
    """Generate every still-missing image sequentially, in a single browser
    (the primary, already logged-in Flow profile)."""
    images    = state["images"]
    image_dir = Path(state["image_dir"])
    image_dir.mkdir(parents=True, exist_ok=True)
    # Episode-level meta carries txt-parsed Flow overrides (flow_video_duration etc.)
    episode_meta = state.get("meta", {})

    logger   = Logger(Path(state["episode_root"]) / "agent_log.txt")
    progress = ProgressTracker(Path(state["episode_root"]) / "progress.json",
                               input_hash=content_hash(state.get("raw_text", "")))

    if not images:
        return {}

    to_generate = [item for item in images if not _is_image_done(item, image_dir, progress)]
    if not to_generate:
        logger.info("Image node: nothing to do")
        return {}

    session = _FlowSession(logger)
    try:
        session.start()
    except Exception as exc:
        logger.error(f"Image node: browser failed to start ({exc}) — leaving all pending images for the retry pass")
        session.close()
        return {}

    videos, stills = _split_by_media(to_generate)
    total = len(to_generate)
    try:
        done = 0
        # Videos first (rotating accounts when credits run out), then ALWAYS
        # restore Image mode so stills — and future runs — generate stills.
        for item in videos:
            done += 1
            logger.info(f"── Media {done}/{total}: prompt {item['number']} (video) ──")
            _generate_video_with_rotation(session, item, episode_meta, image_dir, progress, logger)
            if done < total:
                time.sleep(config.FLOW_SUBMIT_DELAY)
        if stills:
            try:
                session.set_mode("image")
            except Exception as exc:
                logger.error(f"Could not switch Flow to image mode ({exc}) — "
                             f"leaving still prompts for the retry pass")
                stills = []
        for item in stills:
            done += 1
            logger.info(f"── Media {done}/{total}: prompt {item['number']} (image) ──")
            try:
                flow.generate_and_download_one(
                    session.page, item, image_dir, progress, config, logger
                )
            except Exception as exc:
                logger.error(f"Prompt {item['number']} (image) failed: {exc}")
            if done < total:
                time.sleep(config.FLOW_SUBMIT_DELAY)
    except Exception as exc:
        logger.error(f"Image node: session died ({exc}) — remaining images go to the retry pass")
    finally:
        session.close()

    return {}


def image_verify_node(state: AgentState) -> dict:
    """Single join point after the worker fan-out: recomputes image_results
    and resets image_retry_count wholesale from disk state, since no
    individual worker can safely write these shared keys (see module docstring)."""
    images    = state["images"]
    image_dir = Path(state["image_dir"])
    logger    = Logger(Path(state["episode_root"]) / "agent_log.txt")

    if not images:
        logger.info("No image prompts — skipping image pipeline")
        return {"image_results": {"ok": 0, "failed": []}, "image_retry_count": 0}

    missing = _missing(images, image_dir)
    ok      = len(images) - len(missing)
    failed  = [m["number"] for m in missing]

    logger.info(f"Image verify: {ok}/{len(images)} OK, {len(failed)} missing")
    if failed:
        logger.warn(f"Missing image prompts: {failed}")

    return {
        "image_results": {"ok": ok, "failed": failed},
        "image_retry_count": 0,
    }


def image_retry_node(state: AgentState) -> dict:
    """Re-generate only the images that are still missing on disk (single
    browser, primary profile — retries are expected to be small and rare
    compared to the initial batched pass, so they're not further parallelized)."""
    images    = state["images"]
    image_dir = Path(state["image_dir"])
    logger    = Logger(Path(state["episode_root"]) / "agent_log.txt")
    progress  = ProgressTracker(Path(state["episode_root"]) / "progress.json",
                                input_hash=content_hash(state.get("raw_text", "")))
    retries      = state.get("image_retry_count", 0) + 1
    episode_meta = state.get("meta", {})

    missing = _missing(images, image_dir)
    if not missing:
        return {"image_retry_count": retries}

    videos, stills = _split_by_media(missing)
    session = _FlowSession(logger)
    session.start()
    try:
        for item in videos:
            logger.warn(f"Regenerating video prompt {item['number']} (attempt {retries})")
            _generate_video_with_rotation(session, item, episode_meta, image_dir, progress, logger, force=True)
            time.sleep(config.FLOW_SUBMIT_DELAY)
        if stills:
            try:
                session.set_mode("image")
            except Exception as exc:
                logger.error(f"Could not switch Flow to image mode ({exc})")
                stills = []
        for item in stills:
            logger.warn(f"Regenerating prompt {item['number']} (attempt {retries})")
            for attempt in range(1, config.MAX_RETRIES + 1):
                try:
                    flow.generate_and_download_one(
                        session.page, item, image_dir, progress, config, logger, force=True
                    )
                    break
                except Exception as exc:
                    logger.error(f"  Regen attempt {attempt} for {item['number']}: {exc}")
                    if attempt < config.MAX_RETRIES:
                        time.sleep(config.RETRY_DELAY)
            time.sleep(config.FLOW_SUBMIT_DELAY)
    finally:
        session.close()

    return {"image_retry_count": retries}
