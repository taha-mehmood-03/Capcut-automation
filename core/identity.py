"""Single source of truth for episode identity.

The folder name, LangGraph checkpoint thread_id, and CapCut draft name must
all agree, or resume logic reads one episode's state while the build writes
another's (that exact drift is how shorts and long-form episodes ended up
sharing a CapCut draft). Every consumer (agent.py, parse_node,
capcut_build_node, app.py, check_progress.py) derives identity from these
helpers instead of re-assembling the formula locally.
"""
from __future__ import annotations

from pathlib import Path

import config


def episode_folder(meta: dict) -> str:
    """'ep{N}' plus '_short' for shorts, e.g. 'ep3' / 'ep3_short' / 'ep3f9a2c1b'."""
    sfx = "_short" if meta.get("format") == "shorts" else ""
    return f"ep{meta.get('episode', 'x')}{sfx}"


def episode_root(meta: dict) -> Path:
    return config.OUTPUT_DIR / meta.get("channel_dir", "default_project") / episode_folder(meta)


def thread_id(meta: dict) -> str:
    return f"{meta.get('channel_dir', 'default_project')}_{episode_folder(meta)}"


def draft_name(meta: dict) -> str:
    channel_dir = meta.get("channel_dir", "")
    return f"{channel_dir}_{episode_folder(meta)}" if channel_dir else episode_folder(meta)
