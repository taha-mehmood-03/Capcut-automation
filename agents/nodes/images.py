"""image_node, image_verify_node, image_retry_node
Playwright -> Google Flow browser automation, concurrent dual browser lanes.
"""

from __future__ import annotations

import concurrent.futures
import threading
import time
from pathlib import Path

import config
from agents.state import AgentState
from core import flow
from core.flow import CreditExhaustedException
from core.logger import AgentLogger as Logger
from core.progress import ProgressTracker, content_hash

# Thread-safe set of profile paths currently in use by a live browser session.
# Prevents two lanes from opening the same Chrome profile simultaneously,
# which causes "Opening in existing browser session" errors.
_ACTIVE_PROFILES: set[str] = set()
_ACTIVE_PROFILES_LOCK = threading.Lock()


def _acquire_profile(profile_path: Path) -> bool:
    """Try to reserve a profile. Returns False if already in use."""
    key = str(Path(profile_path).resolve())
    with _ACTIVE_PROFILES_LOCK:
        if key in _ACTIVE_PROFILES:
            return False
        _ACTIVE_PROFILES.add(key)
        return True


def _release_profile(profile_path: Path):
    """Release a previously reserved profile."""
    key = str(Path(profile_path).resolve())
    with _ACTIVE_PROFILES_LOCK:
        _ACTIVE_PROFILES.discard(key)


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
    return target.exists() and target.stat().st_size > 0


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

    Starts from ``start_idx`` (default: 0 for videos, 1 for stills)
    and rotates forward (with wrap-around).
    """

    def __init__(self, logger, start_idx: int = 0, is_video_lane: bool = False, profile_dir: Path | None = None):
        self.logger = logger
        self.is_video_lane = is_video_lane
        if not self.is_video_lane:
            # Flow image generation NEVER rotates profiles. Strictly bind to a single profile.
            target = Path(profile_dir or config.FLOW_PROFILE_DIR)
            self.profiles = [target]
            self.idx = 0
        else:
            self.profiles = flow.profile_dirs(config)
            self.idx = start_idx % len(self.profiles)
        self.pw = self.ctx = self.page = None
        self.mode = None        # last configured output mode ("video" / "image")
        self.video_cfg = None   # last resolved (duration, aspect, model, count, quality) tuple
        self.image_cfg = None   # last resolved (aspect, count, res) tuple

    def start(self):
        if not self.is_video_lane:
            # Still image lane: NEVER rotate browser profile. Always use the single assigned profile.
            profile = self.profiles[0]
            if not _acquire_profile(profile):
                self.logger.warn(
                    f"Image lane profile '{profile.name}' is temporarily locked — waiting up to 10s"
                )
                for _ in range(10):
                    time.sleep(1)
                    if _acquire_profile(profile):
                        break
            try:
                self.close()
                _acquire_profile(profile)
                self.pw, self.ctx, self.page = flow.launch(config, self.logger, profile_dir=profile)
                flow.ensure_ready(self.page, config, self.logger)
                self.mode = None
                self.image_cfg = None
                return
            except Exception as exc:
                self.close()
                _release_profile(profile)
                raise Exception(f"Still image browser failed to launch on profile '{profile.name}': {exc}")

        # Video lane: rotatable across FLOW_PROFILE_DIRS when credits are exhausted
        n_profiles = len(self.profiles)
        for _ in range(n_profiles):
            profile = self.profiles[self.idx]
            if not _acquire_profile(profile):
                self.logger.warn(
                    f"Profile '{profile.name}' already in use by another lane — skipping to next"
                )
                self.idx = (self.idx + 1) % n_profiles
                continue

            try:
                self.close()
                self.pw, self.ctx, self.page = flow.launch(config, self.logger, profile_dir=profile)
                flow.ensure_ready(self.page, config, self.logger)
                exhausted, reason = flow.check_credit_exhausted(self.page, self.logger)
                if exhausted:
                    self.logger.warn(
                        f"Flow profile '{profile.name}' has no clip credits ({reason}) — skipping to next profile"
                    )
                    self.close()
                    self.idx = (self.idx + 1) % n_profiles
                    continue
                self.mode = None
                self.video_cfg = None  # new browser — settings unknown, must re-apply
                return
            except Exception as exc:
                self.logger.warn(
                    f"Profile '{profile.name}' failed to launch ({exc}) — trying next available profile"
                )
                self.close()
                _release_profile(profile)
                self.idx = (self.idx + 1) % n_profiles

        raise Exception("All profiles are currently in use or locked by open Chrome processes")


    def set_mode(self, mode: str):
        """Switch between 'image' and 'video' mode using global config defaults."""
        if self.mode != mode:
            flow.configure_output(self.page, mode, config, self.logger)
            self.mode = mode
            if mode != "video":
                self.video_cfg = None   # leaving video mode; forget clip cfg
            if mode != "image":
                self.image_cfg = None   # leaving image mode; forget image cfg

    def set_mode_for_image(self, item: dict, episode_meta: dict):
        """Configure Flow for a specific still image using per-item settings.
        Skips the settings menu entirely when config is unchanged from last call."""
        new_cfg = flow.configure_output_for_image(
            self.page, item, episode_meta, config, self.logger,
            current_cfg=self.image_cfg,
        )
        self.mode = "image"
        self.image_cfg = new_cfg


    def set_mode_for_item(self, item: dict, episode_meta: dict):
        """Configure Flow for a specific video clip using per-item settings."""
        new_cfg = flow.configure_output_for_item(
            self.page, item, episode_meta, config, self.logger,
            current_cfg=self.video_cfg,
        )
        self.mode = "video"
        self.video_cfg = new_cfg

    def rotate(self, item: dict | None = None, episode_meta: dict | None = None):
        """Switch to the next account profile (wraps around); restore mode.
        Only rotates for video lanes — images do not charge credits and NEVER rotate."""
        if not self.is_video_lane or len(self.profiles) <= 1:
            self.logger.info("Image flow does not rotate browser profiles (strictly single profile).")
            return
        self.close()
        self.idx = (self.idx + 1) % len(self.profiles)
        self.logger.warn(
            f"Rotating to Flow profile '{self.profiles[self.idx].name}' "
            f"(index {self.idx}/{len(self.profiles) - 1}) — previous account may be out of credits"
        )
        self.start()
        # Re-apply video settings on the new browser if a clip item is supplied
        if item is not None and episode_meta is not None:
            self.set_mode_for_item(item, episode_meta)

    def close(self):
        profile = self.profiles[self.idx] if self.profiles else None
        if self.pw:
            flow.close(self.pw, self.ctx, self.logger)
            self.pw = self.ctx = self.page = None
            self.mode = None
            self.video_cfg = None
            self.image_cfg = None
        if profile:
            _release_profile(profile)


def _recover_session(session: _FlowSession, mode: str, logger, item=None, episode_meta=None):
    """Attempt to recover a lost Flow editor session.

    Checks if the page is still alive first. If the page is dead or closed,
    closes session state so caller can cleanly rotate/relaunch.
    Returns True if recovery succeeded.
    """
    if session.page is None or session.page.is_closed() or not session.ctx or not session.ctx.pages:
        logger.warn("Browser page is closed or crashed — cannot recover in-place, closing session for rotation/relaunch")
        session.close()
        return False
    try:
        session.page.evaluate("() => document.title")
    except Exception:
        logger.warn("Browser page is unresponsive/closed — rotation required")
        session.close()
        return False
    try:
        flow.ensure_ready(session.page, config, logger)
        session.mode = None   # force mode re-application after recovery
        session.video_cfg = None
        session.image_cfg = None
        if mode == "image":
            session.set_mode_for_image(item, episode_meta) if item else session.set_mode("image")
        elif mode == "video" and item is not None and episode_meta is not None:
            session.set_mode_for_item(item, episode_meta)
        return True
    except Exception as rec_exc:
        logger.error(f"Session recovery failed: {rec_exc}")
        session.close()
        return False


def _generate_video_with_rotation(session: _FlowSession, item: dict,
                                   episode_meta: dict, image_dir: Path,
                                   progress: ProgressTracker, logger,
                                   force=False) -> bool:
    """Try one video clip on the current account; rotate through ALL remaining
    profiles on any failure. Raises on total failure so the caller can track
    exactly which clips failed.
    """
    n_profiles = len(session.profiles)
    for attempt in range(n_profiles):
        # 1. Pre-check: if current profile has exhausted credits, rotate immediately
        try:
            exhausted, reason = flow.check_credit_exhausted(session.page, logger)
            if exhausted:
                logger.warn(
                    f"Profile '{session.profiles[session.idx].name}' has no clip credits ({reason}) — "
                    f"rotating immediately before prompt {item['number']}"
                )
                session.rotate(item=item, episode_meta=episode_meta)
                continue
        except Exception:
            pass

        try:
            session.set_mode_for_item(item, episode_meta)
            flow.generate_and_download_one(
                session.page, item, image_dir, progress, config, logger, force=force
            )
            # Post-download: wait 2 seconds before moving to the next video clip
            time.sleep(2)
            # 2. Post-download check: after each download, check if credits are exhausted
            # (or warning icon appears in prompt box). If so, close profile and rotate to next.
            try:
                exhausted, reason = flow.check_credit_exhausted(session.page, logger)
                if exhausted:
                    logger.warn(
                        f"Clip {item['number']} downloaded, but credits are now exhausted on profile "
                        f"'{session.profiles[session.idx].name}' ({reason}) — "
                        f"closing browser profile and moving to next profile"
                    )
                    session.rotate()
            except Exception:
                pass
            return True
        except CreditExhaustedException as exc:
            logger.warn(
                f"Video prompt {item['number']}: credits exhausted on profile "
                f"'{session.profiles[session.idx].name}' — rotating immediately. ({exc})"
            )
        except Exception as exc:
            logger.error(
                f"Video prompt {item['number']} failed on profile "
                f"'{session.profiles[session.idx].name}': {exc}"
            )
            # If browser/page is closed or crashed, close session immediately to rotate
            if session.page is None or session.page.is_closed():
                logger.warn("Video: browser was closed/crashed — rotating to next profile")
                session.close()
            elif attempt < n_profiles - 1 and not flow._in_editor(session.page):
                logger.warn("Video: editor lost — attempting recovery before rotate")
                if _recover_session(session, "video", logger, item=item, episode_meta=episode_meta):
                    continue  # retry same prompt on recovered session

        if attempt < n_profiles - 1:
            next_idx = (session.idx + 1) % n_profiles
            try:
                session.rotate(item=item, episode_meta=episode_meta)
            except Exception as rexc:
                logger.error(
                    f"Profile '{session.profiles[next_idx].name}' failed to start: {rexc} — "
                    f"trying next profile"
                )
                session.idx = (session.idx + 1) % n_profiles
                try:
                    session.close()
                    session.start()
                except Exception:
                    pass

    raise Exception(
        f"Video prompt {item['number']} failed on ALL {n_profiles} profile(s) — "
        f"clip skipped. Check credits on all accounts."
    )


def _run_video_lane(videos: list[dict], episode_meta: dict, image_dir: Path,
                    progress: ProgressTracker, logger):
    """Lane B: Dedicated worker thread for video clips starting on profile 0 (browser_profile_2)."""
    if not videos:
        return
    session = _FlowSession(logger, start_idx=0, is_video_lane=True)
    try:
        session.start()
        total = len(videos)
        done = 0
        failed_videos = []
        for item in videos:
            done += 1
            logger.info(f"── [Video Lane B] {done}/{total}: prompt {item['number']} (video) ──")
            try:
                _generate_video_with_rotation(session, item, episode_meta, image_dir, progress, logger)
            except Exception as exc:
                logger.error(f"Video prompt {item['number']} permanently failed: {exc}")
                failed_videos.append(item['number'])
            if done < total:
                time.sleep(config.FLOW_SUBMIT_DELAY)
        if failed_videos:
            logger.warn(f"Videos that failed all profiles: {failed_videos}")
    except Exception as exc:
        logger.error(f"Video Lane B session died: {exc}")
    finally:
        session.close()





def _run_still_lane(stills: list[dict], episode_meta: dict, image_dir: Path,
                    progress: ProgressTracker, logger):
    """Lane A: Dedicated worker thread for still images — STRICTLY NO BROWSER ROTATION."""
    if not stills:
        return
    session = _FlowSession(logger, is_video_lane=False, profile_dir=config.FLOW_PROFILE_DIR)
    try:
        session.start()
        total = len(stills)
        done = 0
        for item in stills:
            done += 1
            logger.info(f"── [Still Lane A] {done}/{total}: prompt {item['number']} (image) ──")
            # Apply image settings per-prompt with skip-if-unchanged caching
            try:
                session.set_mode_for_image(item, episode_meta)
            except Exception as exc:
                logger.error(f"Could not configure Flow to image mode ({exc}) — skipping prompt {item['number']}")
                continue

            for attempt in range(1, config.MAX_RETRIES + 1):
                try:
                    flow.generate_and_download_one(
                        session.page, item, image_dir, progress, config, logger
                    )
                    break
                except CreditExhaustedException as exc:
                    # Images do not consume credits — do not abort or rotate
                    logger.warn(f"Prompt {item['number']} (image): credit notice ignored (images charge no credits): {exc}")
                except Exception as exc:
                    logger.error(f"Prompt {item['number']} attempt {attempt}/{config.MAX_RETRIES}: {exc}")
                    if attempt < config.MAX_RETRIES:
                        if not flow._in_editor(session.page):
                            logger.warn(f"Editor lost after prompt {item['number']} — recovering session")
                            if not _recover_session(session, "image", logger, item=item, episode_meta=episode_meta):
                                logger.warn("In-place recovery failed — restarting session on same profile without rotation")
                                try:
                                    session.close()
                                    session.start()
                                    session.set_mode_for_image(item, episode_meta)
                                except Exception as restart_exc:
                                    logger.error(f"Failed to restart still lane: {restart_exc} — stopping lane")
                                    return
                        time.sleep(config.RETRY_DELAY)
            if done < total:
                time.sleep(config.FLOW_SUBMIT_DELAY)
    except Exception as exc:
        logger.error(f"Still Lane A session died: {exc}")
    finally:
        session.close()



# ── Nodes ─────────────────────────────────────────────────────────────────────

def image_node(state: AgentState) -> dict:
    """Generate missing images and videos concurrently across two dedicated
    browser profiles: Lane B (Video clips on profile 0) and Lane A (Still images on profile 1)."""
    images    = state["images"]
    image_dir = Path(state["image_dir"])
    image_dir.mkdir(parents=True, exist_ok=True)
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

    videos, stills = _split_by_media(to_generate)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        futures = []
        if videos:
            futures.append(executor.submit(_run_video_lane, videos, episode_meta, image_dir, progress, logger))
        if stills:
            futures.append(executor.submit(_run_still_lane, stills, episode_meta, image_dir, progress, logger))
        for f in concurrent.futures.as_completed(futures):
            try:
                f.result()
            except Exception as exc:
                logger.error(f"Lane execution error: {exc}")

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

    # 1. Video retries (rotation permitted if credits exhausted)
    if videos:
        v_session = _FlowSession(logger, start_idx=0, is_video_lane=True)
        v_session.start()
        try:
            for item in videos:
                logger.warn(f"Regenerating video prompt {item['number']} (attempt {retries})")
                try:
                    _generate_video_with_rotation(
                        v_session, item, episode_meta, image_dir, progress, logger, force=True
                    )
                except Exception as exc:
                    logger.error(f"Video prompt {item['number']} permanently failed in retry pass: {exc}")
                time.sleep(config.FLOW_SUBMIT_DELAY)
        finally:
            v_session.close()

    # 2. Still image retries (STRICTLY NO BROWSER ROTATION)
    if stills:
        s_session = _FlowSession(logger, is_video_lane=False, profile_dir=config.FLOW_PROFILE_DIR)
        s_session.start()
        try:
            try:
                s_session.set_mode("image")
            except Exception as exc:
                logger.error(f"Could not switch Flow to image mode ({exc})")
                stills = []

            for item in stills:
                logger.warn(f"Regenerating prompt {item['number']} (attempt {retries})")
                for attempt in range(1, config.MAX_RETRIES + 1):
                    try:
                        flow.generate_and_download_one(
                            s_session.page, item, image_dir, progress, config, logger, force=True
                        )
                        break
                    except CreditExhaustedException as exc:
                        logger.warn(
                            f"  Regen {item['number']} (image): credit notice ignored (images charge no credits): {exc}"
                        )
                    except Exception as exc:
                        logger.error(f"  Regen attempt {attempt}/{config.MAX_RETRIES} for {item['number']}: {exc}")
                        if attempt < config.MAX_RETRIES:
                            if not flow._in_editor(s_session.page):
                                logger.warn(f"  Editor lost — recovering session before next attempt")
                                try:
                                    flow.ensure_ready(s_session.page, config, logger)
                                    s_session.mode = None
                                except Exception as rec_exc:
                                    logger.error(f"  Session recovery failed: {rec_exc}")
                            time.sleep(config.RETRY_DELAY)
                time.sleep(config.FLOW_SUBMIT_DELAY)
        finally:
            s_session.close()

    return {"image_retry_count": retries}
