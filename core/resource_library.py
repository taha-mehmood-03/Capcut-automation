"""resource_library — lookup for captured CapCut resource fragments (real
transition/effect/animation/mask/etc. JSON captured from an actual CapCut
project, since these resource IDs cannot be safely invented).

Storage: templates/capcut/resource_library.json, keyed by capability category
(e.g. "transitions", "text_animations_in", "video_effects", "masks", ...).
Each entry: {"name": <human-readable, LLM-facing>, "category": <materials
dict key to clone into>, "is_default": bool, "fragment": {...captured JSON...}}.

Missing file, missing category, or unknown name all degrade gracefully to
None/empty — a category with zero captured entries simply means that
capability isn't available yet, never a hard failure.
"""

from __future__ import annotations

import json
from pathlib import Path

_LIB_PATH = Path(__file__).resolve().parent.parent / "templates" / "capcut" / "resource_library.json"

_cache: dict | None = None


def _load_library() -> dict:
    global _cache
    if _cache is None:
        if _LIB_PATH.exists():
            _cache = json.loads(_LIB_PATH.read_text(encoding="utf-8"))
        else:
            _cache = {}
    return _cache


def reload_library() -> None:
    """Drop the cache so the next lookup re-reads the file from disk (used
    after extract_resources.py writes new entries in the same process)."""
    global _cache
    _cache = None


def find_resource(category: str, name: str | None) -> dict | None:
    """Exact (case-insensitive) name match within a category. None-safe."""
    if not name:
        return None
    for entry in _load_library().get(category, []):
        if entry.get("name", "").strip().lower() == name.strip().lower():
            return entry
    return None


def default_resource(category: str) -> dict | None:
    """The entry marked is_default, else the first entry, else None."""
    entries = _load_library().get(category, [])
    for entry in entries:
        if entry.get("is_default"):
            return entry
    return entries[0] if entries else None


def available_names(category: str) -> list[str]:
    return [e["name"] for e in _load_library().get(category, []) if e.get("name")]


def all_categories() -> list[str]:
    return list(_load_library().keys())
