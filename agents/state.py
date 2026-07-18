"""AgentState — the single shared state TypedDict that flows through
every node in the LangGraph pipeline.

Rules:
- No global mutable state. Everything lives here.
- Nodes read from state, return a partial dict to merge back in.
- The LLM (capcut_plan_node) may only read image_timings — never write it.
"""

from __future__ import annotations

from typing import Any, Optional, TypedDict


class AgentState(TypedDict, total=False):
    # ── Input ──────────────────────────────────────────────────────────────
    raw_text: str           # episode text pasted from Streamlit
    input_path: str         # temp .txt file path written from raw_text
    settings: dict          # {mode, resolution, do_voice, do_images, do_capcut}

    # ── Parsed episode data ────────────────────────────────────────────────
    chapters: list[dict]    # [{id, number, name, text}, ...]
    images: list[dict]      # [{id, number, timestamp, script, prompt, media_type,
                            #   clip_label?, clip_seconds?, clip_aspect?, clip_model?}, ...]
    meta: dict              # {episode, video_title, voice, tts_model, ...}
    episode_root: str       # output/epN/
    voice_dir: str          # output/epN/voice/
    image_dir: str          # output/epN/images/

    # ── Pipeline results ───────────────────────────────────────────────────
    voice_results: dict     # {ok: int, failed: list[str]}
    image_results: dict     # {ok: int, failed: list[str]}

    # ── Timing pipeline (transcribe → align) ──────────────────────────────
    wav_paths: list[str]        # sorted WAV paths per chapter
    wav_durations: list[int]    # per-chapter duration in microseconds
    word_timestamps: list[Any]  # [(word, start_µs, end_µs), ...] from Whisper
    caption_chunks: list[dict]  # [{text, start_us, end_us, words}, ...]
    image_timings: dict         # {image_number: (start_µs, duration_µs)} — SACRED
    flagged_images: list[int]   # images whose timing was interpolated (not matched)

    # ── CapCut Senior Editor ───────────────────────────────────────────────
    edit_plan: Optional[dict]       # serialized EditPlan from LLM
    capcut_result: Optional[dict]   # {name, n_images, duration_us, coverage_ok, ...}
    plan_violations: list[dict]     # violations from the most recent validate_edit_plan() call
    plan_retry_note: str            # corrective note injected into the retry prompt (empty on first attempt)
    plan_retry_count: int           # dedicated retry counter, separate from voice/image retry_count

    # ── Control flow ───────────────────────────────────────────────────────
    # current_phase: set only by single-point (non-concurrent) nodes — parse,
    # route, transcribe, align, capcut_plan/build, report. NOT written by
    # voice/image nodes: those can now run concurrently (LangGraph fans out
    # real threads for "both" mode) and would collide writing the same key
    # (LangGraph raises InvalidUpdateError if two nodes in one step write the
    # same key, even with an identical value) — verified directly.
    current_phase: str   # parse|voice|images|transcribe|align|plan|build|done
    voice_retry_count: int   # dedicated counter for the voice retry loop
    image_retry_count: int   # dedicated counter for the image retry loop (was
                              # a single shared `retry_count` with voice — split
                              # so the two independent retry loops don't collide
                              # or share a budget now that they can run concurrently)
    errors: list[str]
