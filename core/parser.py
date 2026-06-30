import re
from pathlib import Path


def parse_input_file(filepath):
    text = Path(filepath).read_text(encoding="utf-8")

    metadata = {}
    title_match = re.search(r"VIDEO_TITLE:\s*(.+)", text)
    if title_match:
        metadata["video_title"] = title_match.group(1).strip()
    minutes_match = re.search(r"TOTAL_MINUTES:\s*(.+)", text)
    if minutes_match:
        metadata["total_minutes"] = minutes_match.group(1).strip()

    # Optional per-episode TTS config — anything present here OVERRIDES the config.py
    # defaults; anything absent falls back to the default. (Keys are case-insensitive.)
    _tts_keys = {
        "voice": r"VOICE",
        "tts_model": r"(?:TTS_MODEL|VOICE_MODEL)",
        "style": r"VOICE_STYLE",
        "pace": r"VOICE_PACE",
        "accent": r"VOICE_ACCENT",
    }
    for key, pat in _tts_keys.items():
        m = re.search(rf"^{pat}:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
        if m:
            metadata[key] = m.group(1).strip()

    ep_match = re.search(r"EPISODE\s+(\d+)", text, re.IGNORECASE) or \
        re.search(r"\bEP\s*(\d+)", text, re.IGNORECASE)
    metadata["episode"] = ep_match.group(1) if ep_match else "x"

    # Extract TTS style prompt (everything between SECTION 6 header and next SECTION or ===)
    style_match = re.search(
        r"SECTION 6[^\n]*\n=+\n(.*?)(?=\n=+\nSECTION|\Z)",
        text, re.DOTALL
    )
    if style_match:
        metadata["tts_style_prompt"] = style_match.group(1).strip()

    chapters = []
    chapter_blocks = re.findall(
        r"\[CHAPTER_START\](.*?)\[CHAPTER_END\]", text, re.DOTALL
    )
    for block in chapter_blocks:
        chapter = {}
        num = re.search(r"CHAPTER_NUMBER:\s*(.+)", block)
        name = re.search(r"CHAPTER_NAME:\s*(.+)", block)
        chapter_text = re.search(r"CHAPTER_TEXT:\s*(.+)", block, re.DOTALL)
        if num:
            chapter["number"] = num.group(1).strip()
        if name:
            chapter["name"] = name.group(1).strip()
        if chapter_text:
            raw = chapter_text.group(1).strip()
            end_idx = raw.find("\n[")
            if end_idx != -1:
                raw = raw[:end_idx].strip()
            chapter["text"] = raw
        chapter["id"] = f"{chapter.get('number', '00')}_{chapter.get('name', 'unknown')}"
        chapters.append(chapter)

    images = []
    image_blocks = re.findall(
        r"\[IMAGE_START\](.*?)\[IMAGE_END\]", text, re.DOTALL
    )
    seen_ids = set()
    for block in image_blocks:
        image = {}
        num = re.search(r"PROMPT_NUMBER:\s*(.+)", block)
        ts = re.search(r"TIMESTAMP:\s*(.+)", block)
        script = re.search(r"SCRIPT:\s*(.+)", block)
        prompt = re.search(r"IMAGE_PROMPT:\s*(.+)", block, re.DOTALL)
        if num:
            image["number"] = num.group(1).strip()
        if ts:
            image["timestamp"] = ts.group(1).strip()
        image["script"] = script.group(1).strip() if script else ""
        if prompt:
            raw = prompt.group(1).strip()
            end_idx = raw.find("\n[")
            if end_idx != -1:
                raw = raw[:end_idx].strip()
            image["prompt"] = raw
        ts_clean = image.get("timestamp", "0-00").replace(":", "-")
        image["id"] = f"{image.get('number', '000')}_{ts_clean}"
        if image["id"] in seen_ids:
            continue
        seen_ids.add(image["id"])
        images.append(image)

    return chapters, images, metadata
