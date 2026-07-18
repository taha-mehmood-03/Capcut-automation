"""report_node — writes the final run report to disk and marks the
pipeline as done in the state.
"""

from __future__ import annotations

from pathlib import Path

from agents.state import AgentState
from core.logger import AgentLogger as Logger


def report_node(state: AgentState) -> dict:
    episode_root   = Path(state["episode_root"])
    meta           = state.get("meta", {})
    chapters       = state.get("chapters", [])
    images         = state.get("images", [])
    voice_results  = state.get("voice_results") or {}
    image_results  = state.get("image_results") or {}
    capcut_result  = state.get("capcut_result")
    flagged        = state.get("flagged_images", [])
    errors         = state.get("errors", [])
    plan_violations = state.get("plan_violations", [])

    logger = Logger(episode_root / "agent_log.txt")

    ep = meta.get("episode", "?")
    v_ok, v_fail = voice_results.get("ok", 0), voice_results.get("failed", [])
    i_ok, i_fail = image_results.get("ok", 0), image_results.get("failed", [])

    lines = [
        "=" * 60,
        f"{meta.get('channel', 'AUTOMATED STUDIO').upper()} — EPISODE {ep} REPORT",
        f"Video: {meta.get('video_title', '')}",
        "=" * 60,
        "",
        f"Voice  : {v_ok}/{len(chapters)} chapters OK"
        + (f"  | FAILED: {v_fail}" if v_fail else ""),
        f"Images : {i_ok}/{len(images)} prompts OK"
        + (f"  | FAILED: {i_fail}" if i_fail else ""),
    ]

    if flagged:
        lines.append(
            f"Timing : {len(flagged)} image(s) timing interpolated — "
            f"check in CapCut: {flagged}"
        )

    if capcut_result:
        r   = capcut_result
        cov = (
            "OK (images cover full narration)"
            if r.get("coverage_ok")
            else f"GAP {abs(r.get('audio_end_us', 0) - r.get('video_end_us', 0)) / 1e6:.2f}s"
        )
        lines += [
            f"CapCut : project '{r.get('name')}'  ({r.get('duration_us', 0) / 1e6:.1f}s)",
            f"         {r.get('n_images', 0)} images | "
            f"{r.get('n_captions', 0)} captions | coverage {cov}",
        ]
    elif plan_violations:
        lines.append(
            f"CapCut : PLAN REJECTED — {len(plan_violations)} non-negotiable rule "
            "violation(s) survived the automatic retry. Build was skipped."
        )
        lines += [f"         [{v.get('rule')}] {v.get('message')}" for v in plan_violations]
    else:
        lines.append("CapCut : not built or failed")

    if errors:
        lines += ["", "ERRORS:"] + [f"  • {e}" for e in errors]

    lines += ["", "=" * 60, "Open CapCut to find the assembled project.", "=" * 60]

    report_text = "\n".join(lines)
    report_path = episode_root / "report.txt"
    report_path.write_text(report_text, encoding="utf-8")

    logger.info(f"report_node: wrote → {report_path}")
    logger.info(report_text)

    return {"current_phase": "done"}
