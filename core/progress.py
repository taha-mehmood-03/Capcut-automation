import hashlib
import json
import os
import threading
from pathlib import Path


def content_hash(raw_text: str) -> str:
    """md5 of the episode's raw input text — the single formula shared by the
    ProgressTracker guard and agent.py's checkpoint stale-content guard."""
    return hashlib.md5((raw_text or "").encode("utf-8")).hexdigest()


_DEFAULT = {
    "completed_chapters": [],
    "completed_images": [],
    "submitted_prompts": [],
    "downloaded_media": [],
    "baseline_media": None,
    # md5 of the episode's raw input text. Guards against a DIFFERENT episode
    # landing in the same folder and silently reusing this one's completed
    # chapters/images (see ProgressTracker.load).
    "input_hash": None,
}


def _fresh_default() -> dict:
    """A real copy of _DEFAULT, not a shallow _fresh_default() — the list
    values must not be shared between instances. _fresh_default() only copies
    the top-level mapping; every ProgressTracker created without an existing
    file to load (e.g. two fresh episodes in the same long-lived process,
    like a Streamlit server) would otherwise share and mutate the SAME
    completed_chapters/completed_images list objects, corrupting each
    other's progress tracking."""
    return {k: (list(v) if isinstance(v, list) else v) for k, v in _DEFAULT.items()}

# Shared across all ProgressTracker instances (even ones pointed at different
# files) — cheap and simple, and correctness matters more than fine-grained
# per-file locking here since saves are infrequent and small.
_save_lock = threading.Lock()


def _merge_progress(a: dict, b: dict) -> dict:
    """Union-merge two progress dicts field-by-field. Needed because voice and
    image generation can now run concurrently (real threads, via LangGraph's
    fan-out) — each constructs its own ProgressTracker instance pointed at the
    same file, so a naive overwrite-on-save would lose whichever instance's
    marks weren't reflected in the other's in-memory snapshot."""
    merged = _fresh_default()
    for key in ("completed_chapters", "completed_images", "submitted_prompts", "downloaded_media"):
        merged[key] = list(dict.fromkeys((a.get(key) or []) + (b.get(key) or [])))
    merged["baseline_media"] = a.get("baseline_media") if a.get("baseline_media") is not None else b.get("baseline_media")
    merged["input_hash"] = a.get("input_hash") if a.get("input_hash") is not None else b.get("input_hash")
    return merged


class ProgressTracker:
    def __init__(self, progress_file, input_hash=None):
        self.file = Path(progress_file)
        # md5 of the current episode's raw input text. When provided (pipeline
        # writers), load() verifies the stored progress belongs to the SAME
        # input content; readers (UI, check_progress) pass nothing and never
        # trigger a reset.
        self.input_hash = input_hash
        self.data = _fresh_default()
        self.load()

    def load(self):
        if self.file.exists():
            try:
                loaded = json.loads(self.file.read_text(encoding="utf-8"))
                self.data = _fresh_default()
                self.data.update(loaded)
            except (json.JSONDecodeError, OSError):
                self.data = _fresh_default()

        if self.input_hash is not None:
            stored = self.data.get("input_hash")
            if stored is not None and stored != self.input_hash:
                # This folder holds a DIFFERENT episode's progress (input
                # content changed). Archive everything — never let the new
                # episode skip generation based on the old one's marks.
                self._archive_stale(stored)
                self.data = _fresh_default()
            # Stamp the current content so future runs can tell episodes apart
            # (also adopts legacy progress files that pre-date input_hash).
            self.data["input_hash"] = self.input_hash

    def _archive_stale(self, old_hash):
        """Rename progress.json and generated-media folders aside as
        *_stale_<old8> instead of deleting — recoverable, and the fresh run
        starts with a clean folder. Best-effort: a failed rename must never
        block the pipeline."""
        tag = f"stale_{(old_hash or 'unknown')[:8]}"
        try:
            self.file.rename(self.file.with_name(f"progress_{tag}.json"))
        except OSError:
            try:
                self.file.unlink()
            except OSError:
                pass
        # transcript.json describes the OLD episode's audio — if it survives,
        # transcribe_node's cache and align_node would time images against the
        # wrong narration.
        tr = self.file.parent / "transcript.json"
        if tr.exists():
            try:
                tr.rename(self.file.parent / f"transcript_{tag}.json")
            except OSError:
                pass
        for sub in ("voice", "images"):
            d = self.file.parent / sub
            if d.is_dir():
                try:
                    d.rename(self.file.parent / f"{sub}_{tag}")
                except OSError:
                    pass  # e.g. a file inside is open — old media may be reused

    def save(self):
        with _save_lock:
            # Re-read the file and merge our in-memory changes on top before
            # writing, so a concurrent ProgressTracker instance's marks (from
            # another thread) are never clobbered — see _merge_progress.
            current = _fresh_default()
            if self.file.exists():
                try:
                    current.update(json.loads(self.file.read_text(encoding="utf-8")))
                except (json.JSONDecodeError, OSError):
                    pass
            merged = _merge_progress(current, self.data)
            self.data = merged

            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(self.file.suffix + ".tmp")
            tmp.write_text(
                json.dumps(merged, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp, self.file)

    # ── Chapters (voice) ──
    def is_chapter_done(self, chapter_id):
        return chapter_id in self.data["completed_chapters"]

    def mark_chapter_done(self, chapter_id):
        if chapter_id not in self.data["completed_chapters"]:
            self.data["completed_chapters"].append(chapter_id)
            self.save()

    # ── Images (fully done = downloaded) ──
    def is_image_done(self, image_id):
        return image_id in self.data["completed_images"]

    def mark_image_done(self, image_id):
        if image_id not in self.data["completed_images"]:
            self.data["completed_images"].append(image_id)
            self.save()

    # ── Phase 1: submitted prompts (avoid re-submitting on re-run) ──
    def is_submitted(self, prompt_id):
        return prompt_id in self.data["submitted_prompts"]

    def mark_submitted(self, prompt_id):
        if prompt_id not in self.data["submitted_prompts"]:
            self.data["submitted_prompts"].append(prompt_id)
            self.save()

    # ── Phase 2: downloaded media ids (avoid duplicate downloads) ──
    def is_media_downloaded(self, media_id):
        return media_id in self.data["downloaded_media"]

    def mark_media_downloaded(self, media_id):
        if media_id not in self.data["downloaded_media"]:
            self.data["downloaded_media"].append(media_id)
            self.save()

    # ── Baseline: images already in the Flow project before this episode ──
    def has_baseline(self):
        return self.data.get("baseline_media") is not None

    def set_baseline(self, media_ids):
        self.data["baseline_media"] = list(media_ids)
        self.save()

    def baseline(self):
        return self.data.get("baseline_media") or []

    def reset(self):
        self.data = _fresh_default()
        if self.file.exists():
            self.file.unlink()

    @property
    def chapters_done(self):
        return len(self.data["completed_chapters"])

    @property
    def images_done(self):
        return len(self.data["completed_images"])

    def summarize(self, chapters: list, images: list) -> str:
        """Human-readable status report — which chapters/images are already
        done vs. still pending, so you can check progress and confirm what a
        resumed run will (and won't) redo, without running the pipeline."""
        self.load()  # pick up any changes written by another process/thread
        pending_ch = [c for c in chapters if not self.is_chapter_done(c["id"])]
        pending_img = [i for i in images if not self.is_image_done(i["id"])]

        lines = [
            f"Chapters: {len(chapters) - len(pending_ch)}/{len(chapters)} done",
        ]
        if pending_ch:
            lines.append("  Pending: " + ", ".join(c["id"] for c in pending_ch))

        lines.append(f"Images:   {len(images) - len(pending_img)}/{len(images)} done")
        if pending_img:
            preview = ", ".join(i["id"] for i in pending_img[:8])
            more = f" (+{len(pending_img) - 8} more)" if len(pending_img) > 8 else ""
            lines.append(f"  Pending: {preview}{more}")

        return "\n".join(lines)
