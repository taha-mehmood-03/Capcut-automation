import json
from pathlib import Path


_DEFAULT = {
    "completed_chapters": [],
    "completed_images": [],
    "submitted_prompts": [],
    "downloaded_media": [],
    "baseline_media": None,
}


class ProgressTracker:
    def __init__(self, progress_file):
        self.file = Path(progress_file)
        self.data = dict(_DEFAULT)
        self.load()

    def load(self):
        if self.file.exists():
            try:
                loaded = json.loads(self.file.read_text(encoding="utf-8"))
                self.data = dict(_DEFAULT)
                self.data.update(loaded)
            except (json.JSONDecodeError, OSError):
                self.data = dict(_DEFAULT)

    def save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(
            json.dumps(self.data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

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
        self.data = dict(_DEFAULT)
        if self.file.exists():
            self.file.unlink()

    @property
    def chapters_done(self):
        return len(self.data["completed_chapters"])

    @property
    def images_done(self):
        return len(self.data["completed_images"])
