"""capcut_build_node — executes the approved EditPlan.

Runs ONLY after the user clicks "Approve & Build" in the Streamlit UI.
Receives the approved (possibly filtered) edit_plan from state and calls
core.capcut.build_project() with it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import config
from agents.state import AgentState
from core import capcut, identity
from core.logger import AgentLogger as Logger
from core.plan_validation import auto_fix_audio_fades, auto_fix_overlay_overlaps, enforce_style_rules, validate_edit_plan


def _capcut_running() -> bool:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq CapCut.exe", "/NH"],
            capture_output=True, text=True, timeout=10,
        ).stdout
        return "CapCut.exe" in out
    except Exception:
        return False


def capcut_build_node(state: AgentState) -> dict:
    episode_root = Path(state["episode_root"])
    logger       = Logger(episode_root / "agent_log.txt")

    edit_plan     = state.get("edit_plan")
    image_timings = state.get("image_timings")
    flagged_images = state.get("flagged_images")
    # Whisper (via transcribe_node/align_node) always ran to produce image_timings
    # above — that's unaffected by this flag. CAPCUT_CAPTIONS only controls whether
    # we ALSO render our own duplicate subtitle track; default is off in favor of
    # CapCut's own premium Auto Captions run inside the app.
    caption_chunks = state.get("caption_chunks") if getattr(config, "CAPCUT_CAPTIONS", False) else []
    input_path    = state.get("input_path")
    chapters      = state.get("chapters", [])
    parsed_images = state.get("images", [])
    meta          = state.get("meta", {})

    # Final safety net: capcut_plan_node already validated this plan, but the
    # Streamlit approval UI lets the user uncheck individual zooms/transitions/
    # overlays before approving, which can reintroduce a violation on a path
    # that bypasses capcut_plan_node entirely on resume. Hard-stop here rather
    # than silently building a broken project. Overlay overlaps specifically
    # are mechanically resolved first (see auto_fix_overlay_overlaps) since
    # they're trivial to fix and shouldn't block a build over a few hundred ms.
    if edit_plan:
        edit_plan = auto_fix_overlay_overlaps(edit_plan)
        # Re-apply the locked style rules right before the build — the plan
        # may have arrived via an older checkpoint or an edited approval file.
        edit_plan = enforce_style_rules(edit_plan)
        # Repair the mandatory boundary fades too (ch01 in / last chapter out)
        # so a plan that lost them (unchecked in the UI, older checkpoint)
        # gets fixed instead of aborting the build.
        edit_plan = auto_fix_audio_fades(edit_plan, len(chapters))
    violations = validate_edit_plan(edit_plan, parsed_images, chapters)
    if violations:
        for v in violations:
            logger.error(f"Validation Violation [{v['rule']}]: {v['message']}")
        msg = (
            f"CapCut build aborted: the approved plan violates {len(violations)} "
            "non-negotiable rule(s) (see log). This can happen if items were "
            "unchecked in the approval UI. Re-run planning or restore the "
            "unchecked items before approving."
        )
        logger.error(msg)
        return {
            "capcut_result":   None,
            "plan_violations": violations,
            "current_phase":   "build",
            "errors": state.get("errors", []) + [msg] + [v["message"] for v in violations],
        }

    if _capcut_running():
        msg = (
            "CapCut is currently open — close it before building. "
            "CapCut overwrites draft files while running."
        )
        logger.error(msg)
        return {
            "capcut_result": None,
            "current_phase": "build",
            "errors": state.get("errors", []) + [msg],
        }

    # Channel-namespaced CapCut draft name (avoids collisions across channels
    # sharing the same episode number) that also carries the _short suffix so
    # a short and a long episode with the same number never overwrite each
    # other's draft — and so it matches the folder the UI's ready-check watches.
    draft_name = identity.draft_name(meta)

    # Shorts format: flip the canvas to vertical 9:16 before the build.
    # core/capcut.py reads config.CANVAS_W/H at its single canvas-size read
    # site, and agent.py is a one-run process, so a runtime override here is
    # safe and keeps the entire rest of the pipeline format-agnostic.
    video_format = (state.get("settings") or {}).get("format", "video")
    if video_format == "shorts":
        config.CANVAS_W, config.CANVAS_H = 1080, 1920
        logger.info("capcut_build_node: Shorts format — vertical 1080x1920 canvas")

    logger.info(f"capcut_build_node: assembling CapCut draft '{draft_name}'…")
    try:
        result = capcut.build_project(
            episode_root  = episode_root,
            config        = config,
            logger        = logger,
            name          = draft_name,
            input_path    = input_path,
            edit_plan     = edit_plan,
            image_timings = image_timings,
            caption_chunks= caption_chunks,
            chapters      = chapters,
            parsed_images = parsed_images,
            meta          = meta,
            flagged_images= flagged_images,
        )
        logger.info(f"capcut_build_node: ✓ project '{result['name']}' assembled")
        if video_format == "shorts":
            dur_s = (result.get("duration_us") or 0) / 1e6
            if dur_s > 75:
                logger.warn(
                    f"Shorts format but the timeline runs {dur_s:.0f}s — YouTube Shorts cap is ~60-180s "
                    "depending on feature; aim for <=70s. Build kept as-is; trim the narration if needed."
                )
    except Exception as exc:
        logger.error(f"capcut_build_node: assembly failed: {exc}")
        return {
            "capcut_result": None,
            "current_phase": "build",
            "errors": state.get("errors", []) + [f"capcut_build_node: {exc}"],
        }

    return {
        "capcut_result": result,
        "current_phase": "build",
    }
