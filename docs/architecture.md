# CineFlow Architecture

## Overview

CineFlow is a **LangGraph-based agentic pipeline** that takes a structured script and produces a fully assembled CapCut project. It is organized into three layers:

1. **`agents/`** — LangGraph graph topology and node wrappers (thin orchestration layer)
2. **`core/`** — Pure-function pipeline logic (no side effects; all testable in isolation)
3. **`app.py` / `agent.py`** — Entry points (Streamlit UI and CLI)

---

## Graph Topology

```
parse_node
    └─► route_node
            ├─► voice_node ──► voice_retry_node (loop)
            │       └─► transcribe_node ←─────────────────────┐
            │                                                  │
            └─► image_node ──► image_verify_node              │
                    └─► image_retry_node (loop)               │
                            └─► transcribe_node ──────────────┘
                                    └─► align_node
                                            └─► capcut_plan_node
                                                    ├─► capcut_plan_retry_node (loop, once)
                                                    └─► [INTERRUPT: user approves plan]
                                                            └─► capcut_build_node
                                                                    └─► report_node → END
```

**Concurrency:** In `both` mode, `voice_node` and `image_node` run in real concurrent threads (LangGraph fan-out). They re-join at `transcribe_node` via wait nodes (`voice_wait_node`, `images_wait_node`) that prevent the faster branch from triggering `transcribe_node` twice.

---

## State Schema (`agents/state.py`)

The `AgentState` TypedDict flows through every node. Key invariants:

- **`image_timings`** — Written ONLY by `align_node`. The LLM (`capcut_plan_node`) may READ it but never write it. This is sacred — it holds Whisper-derived timestamps.
- **`current_phase`** — Written only by single-threaded nodes (parse, route, transcribe, align, capcut_*). Voice/image nodes do NOT write it (they run concurrently and would collide).
- **`errors`** — Appended-to by any node; never overwritten.

---

## Image Timing Algorithm (`core/align.py`)

The alignment system anchors each image to its spoken narration line using Whisper:

### Phase 1: Chapter Assignment
Dynamic programming assigns each image to the chapter whose narration best matches the image's `SCRIPT:` line by content-word overlap. A greedy forward scan was discarded — one spurious early match collapsed 98/101 images onto a single chapter in production.

### Phase 2: Word-Level Timing
For each chapter, the chapter *script text* words are aligned to the Whisper transcript words via `SequenceMatcher`. This handles paraphrasing (e.g. "eighteen" ↔ "18"). Gaps are linearly interpolated.

### Phase 3: Image Start Lookup
Each image's `SCRIPT:` line is located in the chapter's word-timed text via a sliding content-word window (monotonic within chapter). The real audio timestamp at the best-match position becomes the image's start time.

### Phase 4: Interpolation
Images that couldn't be confidently matched (confidence < 0.5) are interpolated between their confident neighbours, weighted by each image's word count so longer lines get proportionally more screen time.

### Fallback Chain
1. `anchor_to_word_times()` — Full Whisper word-level timing (primary)
2. `script_anchored_timings()` — Chapter-fraction timing without word-level precision (fallback when Whisper has no words)
3. Even spread — Used when nothing can be located at all

---

## CapCut Build System (`core/capcut.py`)

Writes CapCut's draft `.json` format directly (no API — reverse-engineered from CapCut's local draft files). Key sections:

- **Timeline tracks**: `video`, `audio`, `text` (captions), `effect`
- **Image clips**: Placed on the video track with Ken Burns keyframe animation
- **Voice clips**: Placed on the audio track, one per chapter WAV
- **SFX clips**: Whoosh sounds on every image cut, time-aligned to the midpoint of the fade transition
- **Transitions**: Fade between every adjacent image pair
- **Text overlays**: LLM-planned title cards placed on the text track
- **BGM**: Optional second audio track under narration

The whoosh SFX is placed using `CAPCUT_SFX_PEAK_FRACTION` (default 0.5 = centered over the cut), so the peak of the whoosh lands exactly at the frame where the images change. The fade duration is `CAPCUT_FADE_US` (default 400ms).

---

## Voice Generation (`core/ai_studio_voice.py`, `agents/nodes/voice.py`)

Two modes, selected by `config.VOICE_MODE`:

- **`ai_studio`**: Browser automation of `aistudio.google.com/generate-speech`. Uses Playwright/Patchright against a pre-logged-in Chrome profile. Produces high-quality audio from `gemini-2.5-pro-preview-tts`.
- **`api`**: Direct Gemini TTS API call. Faster but lower-tier model.

Chapters are processed sequentially. Each WAV is saved as `voice/chN.wav`.

---

## Image/Video Generation (`core/flow.py`, `agents/nodes/images.py`)

All generation goes through Google Flow (`labs.google/fx/tools/flow`), browser-automated. Multiple Google accounts (`FLOW_PROFILE_DIRS`) are cycled on failure (e.g. credits exhausted).

- **Images**: Generated and downloaded as PNG/JPEG
- **Videos**: `[VIDEO_START]…[VIDEO_END]` blocks produce MP4 clips. Settings (`FLOW_VIDEO_MODEL`, duration, aspect, resolution) are configured in `config.py`.

Progress is tracked per-prompt in `progress.json` so interruptions resume from the last incomplete prompt.

---

## Checkpointing & Resume

State is persisted to `agent_runs.db` (SQLite) after every node via LangGraph's `SqliteSaver`. On restart:

1. The thread is found by its ID (derived from channel + episode number)
2. If state is stale (input file changed, or voice/images deleted), the checkpoint is cleared and the run restarts — but completed artifacts on disk are still skipped
3. If state is valid, the pipeline resumes exactly from the last completed node

---

## Approval Interrupt

The pipeline parks at `interrupt_before=["capcut_build_node"]` after the Senior Editor generates the `EditPlan`. The user reviews zooms, transitions, and text overlays in the Streamlit UI (or CLI), optionally unchecks items, then approves. The approved plan is written back into graph state via `graph.update_state()` before the stream resumes.

---

## SFX Notes

The `whoosh_small.wav` and `impact.wav` assets in `templates/capcut/sfx/` are procedurally synthesized by `templates/capcut/sfx/generate_sfx.py` (stdlib-only, no external dependency). Run that script once to create the files if they don't exist. The large whoosh asset falls back to the captured prototype in `templates/capcut/prototypes.json`.
