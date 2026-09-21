"""align_node — maps each image's SCRIPT: line to an absolute timestamp
using the word-level transcript from transcribe_node.

Deterministic. The LLM must never touch image_timings or flagged_images.
"""

from __future__ import annotations

from pathlib import Path

import config
from agents.state import AgentState
from core.logger import AgentLogger as Logger
from core import align as align_core


def align_node(state: AgentState) -> dict:
    episode_root    = Path(state["episode_root"])
    logger          = Logger(episode_root / "agent_log.txt")

    chapters        = state["chapters"]
    images          = state["images"]
    word_timestamps = state.get("word_timestamps", [])
    wav_durations   = state.get("wav_durations", [])
    episode_meta    = state.get("meta", {})

    logger.info("align_node: anchoring images to word timestamps")

    if not word_timestamps:
        logger.warn("align_node: no word timestamps — falling back to proportional timing")
        timings, flagged = align_core.script_anchored_timings(
            chapters, images, wav_durations
        )
    else:
        try:
            timings, flagged = align_core.anchor_to_word_times(
                chapters, images, word_timestamps, wav_durations
            )
        except Exception as exc:
            logger.error(f"align_node: anchor_to_word_times failed: {exc}, falling back")
            timings, flagged = align_core.script_anchored_timings(
                chapters, images, wav_durations
            )

    if flagged:
        logger.warn(
            f"align_node: {len(flagged)} image(s) timing was interpolated "
            f"(confidence < 0.5): {flagged}"
        )
    else:
        logger.info(f"align_node: all {len(timings)} images anchored cleanly")

    # ── Clip-duration enforcement ──────────────────────────────────────────────
    # If configured (ENFORCE_CLIP_DURATIONS=True), video clips can be stretched
    # to their source footage length. By default (False), strict speech synchronization
    # is maintained: every visual cut triggers precisely as the narrator speaks the
    # prompt's SCRIPT line, perfectly matching speech to visuals without drifting.
    if getattr(config, "ENFORCE_CLIP_DURATIONS", False):
        n_clips = sum(1 for im in images if im.get("media_type") == "video")
        if n_clips:
            before = {k: timings[k] for k in timings}
            timings = align_core.enforce_clip_durations(
                images, timings, episode_meta=episode_meta, cfg=config
            )
            stretched = [
                k for k in timings
                if timings[k][1] != before.get(k, (0, 0))[1]
            ]
            if stretched:
                logger.info(
                    f"align_node: enforce_clip_durations stretched {len(stretched)} clip(s) "
                    f"to their source duration: {stretched}"
                )
            else:
                logger.info("align_node: all video clips already >= source duration, no adjustment needed")
    else:
        logger.info("align_node: speech-anchored sync preserved (exact Whisper timing for all prompts)")

    return {
        "image_timings":  timings,
        "flagged_images": flagged,
        "current_phase":  "align",
    }
