"""parse_node — reads raw_text from state, calls core.parser,
populates chapters, images, meta, and episode directory paths.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from agents.state import AgentState
from core import identity
from core.parser import parse_input_file
from core.progress import ProgressTracker, content_hash


def parse_node(state: AgentState) -> dict:
    raw_text: str = state["raw_text"]

    # Write raw text to a temp file so existing parser can read it
    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", delete=False, encoding="utf-8"
    )
    tmp.write(raw_text)
    tmp.close()
    input_path = tmp.name

    try:
        chapters, images, meta = parse_input_file(input_path)
    except Exception as exc:
        return {
            "input_path": input_path,
            "current_phase": "parse",
            "errors": state.get("errors", []) + [f"parse_node: {exc}"],
        }

    # The agent CLI's --format override (if any) was applied via settings;
    # mirror it into meta so identity helpers see the effective format.
    fmt_override = (state.get("settings") or {}).get("format")
    if fmt_override:
        meta["format"] = fmt_override
    episode_root = str(identity.episode_root(meta))
    voice_dir    = str(Path(episode_root) / "voice")
    image_dir    = str(Path(episode_root) / "images")

    # Runs first on every fresh run: if this folder holds a DIFFERENT
    # episode's progress (content changed — e.g. after agent.py wiped a stale
    # checkpoint), the hash guard archives the old progress.json and media
    # dirs NOW, before the dirs are (re)created and workers consult them.
    _guard = ProgressTracker(Path(episode_root) / "progress.json",
                             input_hash=content_hash(raw_text))
    _guard.save()  # persist the hash stamp so the folder is claimed on disk

    os.makedirs(voice_dir, exist_ok=True)
    os.makedirs(image_dir, exist_ok=True)

    return {
        "input_path":        input_path,
        "chapters":          chapters,
        "images":            images,
        "meta":              meta,
        "episode_root":      episode_root,
        "voice_dir":         voice_dir,
        "image_dir":         image_dir,
        "current_phase":     "parse",
        "voice_retry_count": 0,
        "image_retry_count": 0,
        "errors":            state.get("errors", []),
    }
