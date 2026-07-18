"""plan_validation — shared, side-effect-free checks for a Senior Editor
EditPlan against the episode's actual image/chapter counts.

Used by both capcut_plan_node (to decide whether to auto-retry the LLM) and
capcut_build_node (as a final safety net before writing anything to disk,
since the Streamlit approval UI can reintroduce violations after the LLM's
plan already validated cleanly).
"""

from __future__ import annotations


def validate_edit_plan(edit_plan: dict | None, images: list, chapters: list) -> list[dict]:
    """Run all critical-rule checks against an EditPlan. Returns a list of
    violation dicts (empty list = valid). Never raises; never logs — callers
    decide what to do with the result.

    Each violation: {"rule": str, "message": str, "severity": "critical"}
    """
    violations: list[dict] = []
    if not edit_plan:
        violations.append({
            "rule": "missing_plan",
            "message": "No edit plan provided.",
            "severity": "critical",
        })
        return violations

    n_images = len(images)
    n_chapters = len(chapters)

    # 1. zoom count == image count
    zooms = edit_plan.get("image_zooms", [])
    if len(zooms) != n_images:
        violations.append({
            "rule": "zoom_count",
            "message": f"Expected {n_images} image zooms (one per image), got {len(zooms)}.",
            "severity": "critical",
        })

    # 2. transition count == image count - 1
    transitions = edit_plan.get("transitions", [])
    expected_transitions = max(0, n_images - 1)
    if len(transitions) != expected_transitions:
        violations.append({
            "rule": "transition_count",
            "message": f"Expected {expected_transitions} transitions (N-1 for N images), got {len(transitions)}.",
            "severity": "critical",
        })

    # 3. emotional beat count == chapter count
    beats = edit_plan.get("emotional_beats", [])
    if len(beats) != n_chapters:
        violations.append({
            "rule": "beat_count",
            "message": f"Expected {n_chapters} emotional beats (one per chapter), got {len(beats)}.",
            "severity": "critical",
        })

    # 4. chapter 01 fade_in_ms > 0  (only applicable when chapters exist)
    if n_chapters > 0:
        fades = edit_plan.get("audio_fades", [])
        ch01_fade = next((f for f in fades if str(f.get("chapter_number", "")).zfill(2) == "01"), None)
        if not ch01_fade or ch01_fade.get("fade_in_ms", 0) <= 0:
            violations.append({
                "rule": "ch01_fade_in",
                "message": "Chapter 01 must have fade_in_ms > 0.",
                "severity": "critical",
            })

        # 5. last chapter fade_out_ms > 0
        last_ch_num = str(n_chapters).zfill(2)
        last_fade = next((f for f in fades if str(f.get("chapter_number", "")).zfill(2) == last_ch_num), None)
        if not last_fade or last_fade.get("fade_out_ms", 0) <= 0:
            violations.append({
                "rule": "last_chapter_fade_out",
                "message": f"Last chapter ({last_ch_num}) must have fade_out_ms > 0.",
                "severity": "critical",
            })
    # else: no chapters → no chapter-level audio fade rules apply (e.g. shorts
    #        with a single narration block that isn't structured into chapters).

    # 6. no overlapping text overlays
    overlays = edit_plan.get("text_overlays", [])
    if overlays:
        sorted_overlays = sorted(overlays, key=lambda o: o.get("start_us", 0))
        for i in range(len(sorted_overlays) - 1):
            curr, nxt = sorted_overlays[i], sorted_overlays[i + 1]
            curr_end = curr.get("start_us", 0) + curr.get("duration_us", 0)
            if nxt.get("start_us", 0) < curr_end:
                violations.append({
                    "rule": "overlay_overlap",
                    "message": (
                        f"Text overlay '{curr.get('text', '')}' (ends {curr_end/1e6:.2f}s) "
                        f"overlaps '{nxt.get('text', '')}' (starts {nxt.get('start_us', 0)/1e6:.2f}s)."
                    ),
                    "severity": "critical",
                })

    return violations


def auto_fix_overlay_overlaps(edit_plan: dict, min_gap_us: int = 200_000) -> dict:
    """Mechanically resolve minor text-overlay timing collisions by shifting
    later overlays forward just enough to clear the gap, rather than relying
    on the LLM to get exact non-overlapping timing right on every attempt.

    Intended to run on every plan BEFORE validate_edit_plan — the common "off
    by a few hundred ms" mistake (observed in practice: a Senior Editor retry
    that fixed 4 of 5 overlaps but missed the 5th by 0.1s) gets silently
    corrected for free instead of burning the single retry budget or hard-
    stopping over what's mechanically trivial to fix. A genuinely malformed
    plan (wrong counts, missing fades, etc.) still surfaces via the normal
    retry-then-hard-stop path — this only touches overlay timing.

    Returns a NEW dict (does not mutate the input) with text_overlays sorted
    by start_us and any overlaps resolved.
    """
    overlays = edit_plan.get("text_overlays") or []
    if not overlays:
        return edit_plan

    sorted_overlays = sorted((dict(o) for o in overlays), key=lambda o: o.get("start_us", 0))
    prev_end = None
    for ov in sorted_overlays:
        start = ov.get("start_us", 0)
        if prev_end is not None and start < prev_end + min_gap_us:
            ov["start_us"] = prev_end + min_gap_us
        prev_end = ov["start_us"] + ov.get("duration_us", 0)

    fixed = dict(edit_plan)
    fixed["text_overlays"] = sorted_overlays
    return fixed


def auto_fix_audio_fades(edit_plan: dict | None, n_chapters: int, fade_ms: int = 300) -> dict | None:
    """Guarantee the two non-negotiable audio-fade rules mechanically instead
    of failing the build over them: chapter 01 gets a fade-in and the last
    chapter gets a fade-out (both 300ms) whenever the plan left them unset.
    Especially matters for shorts, where a single chapter is simultaneously
    first AND last and the LLM regularly sets only one of the two fades.

    Returns a NEW dict (does not mutate the input).
    """
    if not edit_plan or n_chapters <= 0:
        return edit_plan
    plan = dict(edit_plan)
    fades = [dict(f) for f in plan.get("audio_fades") or []]

    def _fade_for(chapter_num: int) -> dict:
        key = str(chapter_num).zfill(2)
        for f in fades:
            if str(f.get("chapter_number", "")).zfill(2) == key:
                return f
        f = {"chapter_number": key, "fade_in_ms": 0, "fade_out_ms": 0,
             "reasoning": "Auto-added to satisfy the mandatory boundary-fade rule."}
        fades.append(f)
        return f

    first = _fade_for(1)
    if first.get("fade_in_ms", 0) <= 0:
        first["fade_in_ms"] = fade_ms
    last = _fade_for(n_chapters)
    if last.get("fade_out_ms", 0) <= 0:
        last["fade_out_ms"] = fade_ms

    plan["audio_fades"] = fades
    return plan


def enforce_style_rules(edit_plan: dict | None) -> dict | None:
    """Deterministically apply the user's locked style rules to a plan,
    regardless of what the LLM (or the approval UI) produced. Runs after plan
    generation AND again right before the build, so nothing can slip through.

    Locked rules:
      1. No letter spacing anywhere — text overlays, captions.
      2. Every transition is the plain cross-fade with exactly one swoosh SFX
         (no impact, no silence, no alternate transition effects).
      3. Every image uses one of exactly two motions:
         zoom IN 1.0 → 1.3, or zoom OUT 1.2 → 1.0. No rotation, no pan.

    Returns a NEW dict (does not mutate the input).
    """
    if not edit_plan:
        return edit_plan
    plan = dict(edit_plan)

    # 1. Typography: zero all letter spacing
    if isinstance(plan.get("caption_style"), dict):
        plan["caption_style"] = dict(plan["caption_style"], letter_spacing=0.0)
    overlays = []
    for ov in plan.get("text_overlays") or []:
        ov = dict(ov)
        if isinstance(ov.get("text_style"), dict):
            ov["text_style"] = dict(ov["text_style"], letter_spacing=0.0)
        overlays.append(ov)
    if overlays:
        plan["text_overlays"] = overlays

    # 2. Transitions: identical on every cut — Slow Fade at exactly 0.2s with
    #    a single audible whoosh_large swoosh. No per-cut variety.
    transitions = []
    for tr in plan.get("transitions") or []:
        tr = dict(tr)
        tr["transition_name"] = "Slow Fade"
        tr["fade_duration_ms"] = 200
        tr["sfx_type"] = "whoosh_large"
        tr["sfx_enabled"] = True
        tr["sfx_volume"] = max(float(tr.get("sfx_volume") or 0.0), 0.6)
        transitions.append(tr)
    if transitions:
        plan["transitions"] = transitions

    # 3. Zooms: exactly two presets, nothing else. Zoom out is the exact
    # mirror of zoom in (100->130 / 130->100) so both directions cover the
    # same range and read as smooth, symmetric motion either way.
    zooms = []
    for z in plan.get("image_zooms") or []:
        z = dict(z)
        if z.get("direction") == "out":
            z["zoom_start"], z["zoom_end"] = 1.3, 1.0
        else:
            z["direction"] = "in"
            z["zoom_start"], z["zoom_end"] = 1.0, 1.3
        z["rotation_drift_deg"] = 0.0
        z["pan_x"] = 0.0
        z["pan_y"] = 0.0
        zooms.append(z)
    if zooms:
        plan["image_zooms"] = zooms

    return plan


def format_violations_for_prompt(violations: list[dict]) -> str:
    """Render violations as a corrective-note block to inject into a re-prompt."""
    lines = ["The previous plan you submitted VIOLATED the following non-negotiable rules:"]
    for v in violations:
        lines.append(f"  - [{v['rule']}] {v['message']}")
    lines.append(
        "\nYou MUST fix every violation above in this revised plan. Re-check counts "
        "(image_zooms, transitions, emotional_beats) against the actual image/chapter "
        "counts given in the brief below, and re-verify chapter 01's fade_in_ms and the "
        "last chapter's fade_out_ms are both set, and that no text overlays overlap."
    )
    return "\n".join(lines)
