"""extract_resources.py — pull newly-captured CapCut resources (transitions,
text animations, video effects/filters, color curves, masks, audio effects,
...) out of a real CapCut project you just built, and add them to
templates/capcut/resource_library.json.

Why this exists: CapCut's real effect/transition/mask resource IDs are
proprietary catalog entries that cannot be safely invented — they only exist
by capturing them from a real CapCut project. A fresh CapCut project's
draft_content.json ships all ~45 material categories as empty lists, so
ANYTHING non-empty in a capture project is something you just added.

Usage:
    # Dry run (default) — prints what WOULD be added, writes nothing:
    python templates/capcut/extract_resources.py "my_capture_project"

    # Actually write the new entries into resource_library.json:
    python templates/capcut/extract_resources.py "my_capture_project" --commit

    # You can also pass a full path instead of a bare project name:
    python templates/capcut/extract_resources.py "C:/path/to/draft_content.json" --commit

Fonts are NOT handled by this script — font identity's exact JSON location is
still unverified (see the plan doc); that needs a dedicated 2-font diff
investigation before any font-registry code is written.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import config  # noqa: E402

_LIB_PATH = Path(__file__).resolve().parent / "resource_library.json"

# materials-dict category -> (registry category, how to find a name)
_DIRECT_CATEGORY_MAP = {
    "transitions":   "transitions",
    "effects":       "video_effects",
    "video_effects": "video_effects",
    "color_curves":  "color_curves",
    "common_mask":   "masks",
    "chromas":       "masks",
    "audio_effects": "audio_effects",
    "stickers":      "stickers",
    "green_screens": "masks",
}

# categories we deliberately skip (handled elsewhere, or too noisy/unrelated
# to be worth extracting generically)
_SKIP_CATEGORIES = {
    "texts", "caption_text_material",  # fonts — needs a dedicated diff investigation
    "videos", "audios", "images",       # raw media, not reusable resources
    "speeds", "hsl", "canvases", "loudnesses", "vocal_separations",
    "sound_channel_mappings", "material_colors", "placeholder_infos", "beats",
}


def _resolve_draft_path(target: str) -> Path:
    p = Path(target)
    if p.suffix == ".json" and p.exists():
        return p
    if p.is_dir():
        candidate = p / "draft_content.json"
        if candidate.exists():
            return candidate
    # Treat as a bare project name under the configured CapCut draft dir
    candidate = Path(config.CAPCUT_DRAFT_DIR) / target / "draft_content.json"
    if candidate.exists():
        return candidate
    raise FileNotFoundError(
        f"Could not find a draft_content.json for '{target}' "
        f"(checked: {candidate})"
    )


def _load_registry() -> dict:
    if _LIB_PATH.exists():
        return json.loads(_LIB_PATH.read_text(encoding="utf-8"))
    return {}


def _existing_ids(registry: dict) -> set[tuple[str, str]]:
    ids = set()
    for entries in registry.values():
        if not isinstance(entries, list):
            continue
        for e in entries:
            frag = e.get("fragment", {})
            key = (str(frag.get("effect_id", "")), str(frag.get("resource_id", "")))
            if key != ("", ""):
                ids.add(key)
    return ids


def _classify_effect_like(materials_key: str, material: dict) -> str:
    """For the 'effects'/'video_effects' categories specifically, CapCut may
    store both true Effects and Filters under the same materials key,
    distinguished only by category_name — route by that signal, defaulting
    to video_effects when unclear (medium confidence; always printed for
    manual review)."""
    cat_name = (material.get("category_name") or "").lower()
    if "filter" in cat_name:
        return "filters"
    return _DIRECT_CATEGORY_MAP.get(materials_key, "video_effects")


def extract(draft_path: Path) -> tuple[dict, list[str]]:
    """Returns (new_entries_by_category, notes) — does not write anything."""
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    materials = draft.get("materials", {})
    registry = _load_registry()
    existing = _existing_ids(registry)

    new_entries: dict[str, list[dict]] = {}
    notes: list[str] = []

    def _add(reg_category: str, name: str, fragment: dict, source_key: str):
        eff_id = str(fragment.get("effect_id", fragment.get("id", "")))
        res_id = str(fragment.get("resource_id", ""))
        if (eff_id, res_id) in existing:
            return
        existing.add((eff_id, res_id))
        new_entries.setdefault(reg_category, []).append({
            "name": name or f"Unnamed ({source_key})",
            "category": source_key,
            "is_default": False,
            "fragment": fragment,
        })

    for materials_key, items in materials.items():
        if not items or materials_key in _SKIP_CATEGORIES:
            continue

        if materials_key == "material_animations":
            for group in items:
                for anim in group.get("animations", []):
                    anim_type = anim.get("type", "in")
                    reg_cat = {
                        "in": "text_animations_in",
                        "out": "text_animations_out",
                        "emphasis": "text_animations_emphasis",
                    }.get(anim_type, "text_animations_in")
                    # Wrap as a standalone single-animation group, matching the
                    # captured shape of the existing "Slide To Type" entry.
                    frag = {
                        "id": group.get("id", ""),
                        "type": "sticker_animation",
                        "multi_language_current": group.get("multi_language_current", "none"),
                        "animations": [anim],
                    }
                    _add(reg_cat, anim.get("name", ""), frag, "material_animations")
            continue

        if materials_key in ("effects", "video_effects"):
            for mat in items:
                reg_cat = _classify_effect_like(materials_key, mat)
                notes.append(
                    f"'{mat.get('name', '?')}' in materials.{materials_key} "
                    f"(category_name={mat.get('category_name', '?')!r}) -> routed to '{reg_cat}' — verify."
                )
                _add(reg_cat, mat.get("name", ""), mat, materials_key)
            continue

        reg_cat = _DIRECT_CATEGORY_MAP.get(materials_key)
        if reg_cat:
            for mat in items:
                _add(reg_cat, mat.get("name", ""), mat, materials_key)
            continue

        # Unclassified but non-empty category — future-proofing: file it under
        # its own materials-dict key name so nothing is silently dropped, and
        # flag it for manual review.
        notes.append(f"Unclassified non-empty category 'materials.{materials_key}' ({len(items)} item(s)) — inspect manually.")
        for mat in items:
            _add(materials_key, mat.get("name", ""), mat, materials_key)

    return new_entries, notes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", help="CapCut project name (under CAPCUT_DRAFT_DIR) or a path to draft_content.json")
    ap.add_argument("--commit", action="store_true", help="Actually write new entries into resource_library.json (default: dry-run)")
    args = ap.parse_args()

    draft_path = _resolve_draft_path(args.project)
    print(f"Reading: {draft_path}")

    new_entries, notes = extract(draft_path)

    if not new_entries:
        print("No new resources found (either nothing captured, or everything already in the registry).")
        return

    print("\n=== NEW RESOURCES FOUND ===")
    total = 0
    for reg_cat, entries in new_entries.items():
        print(f"\n[{reg_cat}]  ({len(entries)} new)")
        for e in entries:
            frag = e["fragment"]
            print(f"  - {e['name']!r}  (effect_id={frag.get('effect_id', frag.get('id'))}, "
                  f"category_name={frag.get('category_name', '?')!r})")
            total += 1

    if notes:
        print("\n=== NOTES (review before committing) ===")
        for n in notes:
            print(f"  ! {n}")

    if not args.commit:
        print(f"\nDry run — {total} new entries would be added. Re-run with --commit to write them.")
        return

    registry = _load_registry()
    for reg_cat, entries in new_entries.items():
        registry.setdefault(reg_cat, []).extend(entries)
    _LIB_PATH.write_text(json.dumps(registry, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nCommitted {total} new entries to {_LIB_PATH}")


if __name__ == "__main__":
    main()
