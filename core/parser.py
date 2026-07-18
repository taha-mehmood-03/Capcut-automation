import hashlib
import re
from pathlib import Path


def parse_input_file(filepath):
    text = Path(filepath).read_text(encoding="utf-8")
    lines = text.splitlines()

    metadata = {}

    # ── Video Title ────────────────────────────────────────────────────────────
    # Priority: explicit key first, then bare "Title:" line, then the file's
    # first header line (e.g. "SHORT #1 — MY BUSINESS PARTNER STOLE EVERYTHING")
    title_match = (
        re.search(r"^VIDEO_TITLE:\s*(.+)", text, re.IGNORECASE | re.MULTILINE) or
        re.search(r"^Topic:\s*(.+)",       text, re.IGNORECASE | re.MULTILINE) or
        re.search(r"^Title:\s*(.+)",       text, re.IGNORECASE | re.MULTILINE)
    )
    if title_match:
        metadata["video_title"] = title_match.group(1).strip()
    else:
        # Header line: "SHORT #1 — MY BUSINESS PARTNER STOLE EVERYTHING"
        # Strip the leading episode token to get the real title.
        if lines:
            raw_first = lines[0].strip()
            title_candidate = re.sub(
                r"^(?:SHORT|EPISODE|EP)\s*#?\s*\d+\s*[-–—]+\s*", "",
                raw_first, flags=re.IGNORECASE
            ).strip()
            # Only use it if something meaningful remains
            if title_candidate and title_candidate != raw_first:
                metadata["video_title"] = title_candidate

    # ── Channel ────────────────────────────────────────────────────────────────
    # 1. Explicit CHANNEL: or CHANNEL_NAME: key (always wins).
    # 2. Header-line heuristic — only look at the very first line.
    # 3. "Subscribe to <Channel Name>" anywhere in the body (used by Grateful
    #    Hearts scripts as a sign-off, which is a reliable signal).
    # 4. Filename clues.
    # Deliberately NOT doing a broad keyword search through the entire body text
    # because stray mentions ("same as Scales and Tails") will misfire.
    channel_match = re.search(
        r"^(?:CHANNEL|CHANNEL_NAME):\s*(.+)", text, re.IGNORECASE | re.MULTILINE
    )
    if channel_match:
        raw_channel = channel_match.group(1).strip()
        # Strip niche/sub-tags that follow " | " on the same line
        # e.g. "Grateful Hearts | Niche: Emotional Fiction" → "Grateful Hearts"
        raw_channel = re.split(r"\s*\|\s*", raw_channel)[0].strip()
        metadata["channel"] = raw_channel
    else:
        # "Subscribe to Grateful Hearts." / "Follow Grateful Hearts"
        sub_match = re.search(
            r"(?:Subscribe|Follow)\s+(?:to\s+)?([A-Z][A-Za-z &]+?)(?:\.|$)",
            text, re.MULTILINE
        )
        if sub_match:
            metadata["channel"] = sub_match.group(1).strip()
        else:
            filename_lower = Path(filepath).name.lower()
            if "abyss" in filename_lower:
                metadata["channel"] = "The Abyss Report"
            elif "scales" in filename_lower:
                metadata["channel"] = "Scales & Tails"
            elif "grateful" in filename_lower:
                metadata["channel"] = "Grateful Hearts"
            else:
                metadata["channel"] = "Default Project"

    # Convert channel name to safe directory name (lowercase snake_case)
    metadata["channel_dir"] = re.sub(
        r"[^a-zA-Z0-9]+", "_", metadata["channel"].lower()
    ).strip("_")

    # ── Runtime ───────────────────────────────────────────────────────────────
    minutes_match = (
        re.search(r"TOTAL_MINUTES:\s*(.+)", text, re.IGNORECASE) or
        re.search(r"~(\d+[\d:]*)\s*runtime",  text, re.IGNORECASE)
    )
    if minutes_match:
        metadata["total_minutes"] = minutes_match.group(1).strip()

    # ── Per-episode TTS overrides ──────────────────────────────────────────────
    _tts_keys = {
        "voice":     r"VOICE",
        "tts_model": r"(?:TTS_MODEL|VOICE_MODEL)",
        "style":     r"VOICE_STYLE",
        "pace":      r"VOICE_PACE",
        "accent":    r"VOICE_ACCENT",
    }
    for key, pat in _tts_keys.items():
        m = re.search(rf"^{pat}:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
        if m:
            metadata[key] = m.group(1).strip()

    # ── Per-episode Google Flow video overrides ────────────────────────────────
    # These override config.py for the whole episode; individual [VIDEO_START]
    # blocks can further override per-clip via CLIP_SECONDS / CLIP_ASPECT / CLIP_MODEL.
    _flow_keys = {
        "flow_video_duration": r"FLOW_VIDEO_DURATION",
        "flow_video_aspect":   r"FLOW_VIDEO_ASPECT",
        "flow_video_model":    r"FLOW_VIDEO_MODEL",
        "flow_video_count":    r"FLOW_VIDEO_COUNT",
    }
    for key, pat in _flow_keys.items():
        m = re.search(rf"^{pat}:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
        if m:
            metadata[key] = m.group(1).strip()

    # ── Episode number ─────────────────────────────────────────────────────────
    ep_match = (
        re.search(r"EPISODE\s+(\d+)", text, re.IGNORECASE) or
        re.search(r"\bEP\s*(\d+)",   text, re.IGNORECASE) or
        re.search(r"SHORT\s*#?\s*(\d+)", text, re.IGNORECASE)   # "SHORT #1"
    )
    # No explicit number → derive a stable id from the script content so two
    # different unmarked episodes never share a folder/thread, while the same
    # script re-uploaded still resumes its own state.
    metadata["episode"] = (
        ep_match.group(1) if ep_match
        else hashlib.md5(text.encode("utf-8")).hexdigest()[:8]
    )

    # ── Format (long-form vs. shorts) ─────────────────────────────────────────
    # Detect "shorts" when:
    #   a) FORMAT: line contains "short" / "shorts"
    #   b) The very first line of the file contains "SHORT #N"
    fmt_match  = re.search(r"^FORMAT:\s*(.+)", text, re.IGNORECASE | re.MULTILINE)
    _fmt_val   = fmt_match.group(1).lower() if fmt_match else ""
    _first_line = lines[0].lower() if lines else ""
    _is_short  = (
        any(tok in _fmt_val for tok in ("short", "shorts")) or
        bool(re.search(r"short\s*#?\s*\d+", _first_line))
    )
    metadata["format"] = "shorts" if _is_short else "video"

    # ── TTS Style prompt (SECTION 6 in long-form files) ───────────────────────
    style_match = re.search(
        r"SECTION 6[^\n]*\n=+\n(.*?)(?=\n=+\nSECTION|\Z)",
        text, re.DOTALL
    )
    if style_match:
        metadata["tts_style_prompt"] = style_match.group(1).strip()

    # ══════════════════════════════════════════════════════════════════════════
    # Chapter extraction — 4 fallbacks, tried in order until chapters are found
    # ══════════════════════════════════════════════════════════════════════════

    chapters = []

    # ── Fallback 1: [CHAPTER_START]…[CHAPTER_END] tag blocks ─────────────────
    chapter_blocks = re.findall(
        r"\[CHAPTER_START\](.*?)\[CHAPTER_END\]", text, re.DOTALL
    )
    for block in chapter_blocks:
        chapter = {}
        num          = re.search(r"CHAPTER_NUMBER:\s*(.+)", block)
        name         = re.search(r"CHAPTER_NAME:\s*(.+)",   block)
        chapter_text = re.search(r"CHAPTER_TEXT:\s*(.+)",   block, re.DOTALL)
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

    # ── Fallback 2: "CHAPTER N — Name" linear headers ─────────────────────────
    if not chapters:
        matches = list(re.finditer(
            r"^CHAPTER\s+(\d+)\s*[-–—]\s*([^\n(]+)(?:\((.*?)\))?$",
            text, re.IGNORECASE | re.MULTILINE
        ))
        for i, match in enumerate(matches):
            num      = match.group(1).strip()
            name_raw = match.group(2).strip()
            name     = re.sub(r"[^a-z0-9]+", "_", name_raw.lower()).strip("_")

            start_pos = match.end()
            end_pos   = matches[i + 1].start() if i + 1 < len(matches) else len(text)

            chapter_text = text[start_pos:end_pos].strip()
            boundaries = [
                chapter_text.find("==="),
                chapter_text.find("\nSECTION"),
                chapter_text.find("\n---"),
                chapter_text.find("[IMAGE_START]"),
                chapter_text.find("[CHAPTER_START]"),
            ]
            valid = [b for b in boundaries if b != -1]
            if valid:
                chapter_text = chapter_text[:min(valid)].strip()

            chapters.append({
                "number": num.zfill(2),
                "name":   name,
                "text":   chapter_text,
                "id":     f"{num.zfill(2)}_{name}",
            })

    # ── Fallback 3: "--- <slug>.txt ---" paste-ready blocks ──────────────────
    # Handles two sub-variants:
    #   a) --- 01_whale_fall_full_script.txt ---  (numeric prefix, e.g. Abyss Report)
    #   b) --- short1_business_partner.txt ---    (word+digit prefix, e.g. Grateful Hearts)
    # The slug is derived from the filename stem, suffixes like _full_script stripped.
    if not chapters:
        paste_matches = list(re.finditer(
            # Capture everything between "--- " and " ---" as the full stem
            r"^---\s*(.+?)(?:\.txt)?\s*---\s*\n(.*?)(?=^---\s*.+?---|\Z)",
            text, re.IGNORECASE | re.MULTILINE | re.DOTALL
        ))
        for i, m in enumerate(paste_matches):
            stem     = m.group(1).strip()
            body     = m.group(2).strip()

            # Try to extract a numeric prefix (NN_) from the stem
            num_match = re.match(r"^(\d+)[_-](.+)$", stem)
            if num_match:
                num      = num_match.group(1)
                slug_raw = num_match.group(2)
            else:
                # "short1_business_partner_betrayal" → num=1, slug from remainder
                word_num = re.match(r"^[a-z]+(\d+)[_-](.+)$", stem, re.IGNORECASE)
                if word_num:
                    num      = word_num.group(1)
                    slug_raw = word_num.group(2)
                else:
                    num      = str(i + 1)
                    slug_raw = stem

            # Strip trailing _full_script / _script / _narration suffixes
            slug = re.sub(
                r"_(full_script|script|narration|voiceover)$",
                "", slug_raw, flags=re.IGNORECASE
            )
            name = re.sub(r"[^a-z0-9]+", "_", slug.lower()).strip("_")

            # Trim body at any section boundary that leaked in
            for sentinel in ("===", "\nSECTION", "[IMAGE_START]", "[CHAPTER_START]"):
                idx = body.find(sentinel)
                if idx != -1:
                    body = body[:idx].strip()

            chapters.append({
                "number": str(num).zfill(2),
                "name":   name,
                "text":   body,
                "id":     f"{str(num).zfill(2)}_{name}",
            })

    # ── Fallback 4: Plain paragraph under SECTION 5 ───────────────────────────
    # Used by shorts packages with no chapter markers — entire script is one
    # paragraph under "SECTION 5 — FULL NARRATION SCRIPT (70 seconds)".
    # Only matches SECTION 5 to avoid pulling tag lists from SECTION 4.
    if not chapters:
        sec5 = re.search(
            r"SECTION\s+5[^\n]*\n=+\n\s*\n?(.*?)(?=\n=+\n|\Z)",
            text, re.DOTALL | re.IGNORECASE
        )
        if sec5:
            body = sec5.group(1).strip()
            for sentinel in ("[IMAGE_START]", "[VIDEO_START]", "[CHAPTER_START]", "\n==="):
                idx = body.find(sentinel)
                if idx != -1:
                    body = body[:idx].strip()
            if body:
                title_slug = metadata.get("video_title", "narration")
                title_slug = re.sub(
                    r"[^a-z0-9]+", "_", title_slug.lower()
                ).strip("_")[:40]
                chapters.append({
                    "number": "01",
                    "name":   title_slug,
                    "text":   body,
                    "id":     f"01_{title_slug}",
                })

    # ══════════════════════════════════════════════════════════════════════════
    # Media extraction — [IMAGE_START]…[IMAGE_END] and [VIDEO_START]…[VIDEO_END]
    # tag blocks, kept in document order in a single list. VIDEO blocks carry a
    # VIDEO_PROMPT and become 8s Flow video clips; everything else downstream
    # (alignment by number + SCRIPT, edit-plan counts) treats both kinds alike.
    # ══════════════════════════════════════════════════════════════════════════
    images = []
    image_blocks = list(re.finditer(
        r"\[(IMAGE|VIDEO)_START\](.*?)\[\1_END\]", text, re.DOTALL
    ))
    seen_ids = set()
    video_count = 0
    image_count = 0
    accumulated_seconds = 0.0

    for idx, match in enumerate(image_blocks):
        kind = match.group(1)
        block = match.group(2)
        start_idx = match.start()

        image = {"media_type": "video" if kind == "VIDEO" else "image"}

        # 1. Parse or auto-assign CLIP/PROMPT Number
        num = re.search(r"(?:PROMPT|CLIP)_NUMBER:\s*(.+)", block)
        if num:
            raw_num = num.group(1).strip()
        else:
            if kind == "VIDEO":
                video_count += 1
                raw_num = f"V{video_count:02d}"
            else:
                image_count += 1
                raw_num = str(image_count)

        digits = re.sub(r"\D", "", raw_num)
        if raw_num[:1].upper() == "V" and digits:
            image["clip_label"] = raw_num
            image["number"] = str(900 + int(digits))
        else:
            image["number"] = raw_num

        # 2. Parse or backward-resolve SCRIPT (robust multiline)
        script_m = re.search(r"SCRIPT:\s*(.*)", block)
        if script_m:
            start_pos = script_m.end()
            script_body = block[start_pos:].strip()
            if script_body.startswith('"'):
                next_q = script_body.find('"', 1)
                script_val = script_body[1:next_q].strip() if next_q != -1 else script_body[1:].strip()
            elif script_body.startswith("'"):
                next_q = script_body.find("'", 1)
                script_val = script_body[1:next_q].strip() if next_q != -1 else script_body[1:].strip()
            else:
                val_lines = []
                for line in script_body.splitlines():
                    line_strip = line.strip()
                    if not line_strip:
                        break
                    if re.match(r"^(?:PROMPT_NUMBER|CLIP_NUMBER|TIMESTAMP|CLIP_SECONDS|CLIP_ASPECT|CLIP_MODEL|CLIP_COUNT|IMAGE_PROMPT|VIDEO_PROMPT):", line_strip, re.IGNORECASE):
                        break
                    val_lines.append(line_strip)
                script_val = " ".join(val_lines).strip()
            image["script"] = re.sub(r"\s+", " ", script_val)
        else:
            # Look backward for SCRIPT (narration...): "..." or SCRIPT: "..."
            preceding_text = text[:start_idx]
            script_header_matches = list(re.finditer(r"SCRIPT\s*(?:\([^)]+\))?:\s*", preceding_text, re.IGNORECASE))
            if script_header_matches:
                last_header = script_header_matches[-1]
                header_end = last_header.end()
                script_body = preceding_text[header_end:].strip()
                if script_body.startswith('"'):
                    next_quote_idx = script_body.find('"', 1)
                    script_val = script_body[1:next_quote_idx].strip() if next_quote_idx != -1 else script_body[1:].strip()
                elif script_body.startswith("'"):
                    next_quote_idx = script_body.find("'", 1)
                    script_val = script_body[1:next_quote_idx].strip() if next_quote_idx != -1 else script_body[1:].strip()
                else:
                    val_lines = []
                    for line in script_body.splitlines():
                        line_strip = line.strip()
                        if not line_strip:
                            break
                        if re.match(r"^(?:SECTION|CHAPTER|\[IMAGE_START|\[VIDEO_START|PROMPT_NUMBER|CLIP_NUMBER|TIMESTAMP):", line_strip, re.IGNORECASE):
                            break
                        val_lines.append(line_strip)
                    script_val = " ".join(val_lines).strip()
                image["script"] = re.sub(r"\s+", " ", script_val)
            else:
                image["script"] = ""

        # 3. Parse or auto-extract overrides (VIDEO blocks only)
        if kind == "VIDEO":
            _sec_m   = re.search(r"^CLIP_SECONDS:\s*(.+)$",  block, re.IGNORECASE | re.MULTILINE)
            _asp_m   = re.search(r"^CLIP_ASPECT:\s*(.+)$",   block, re.IGNORECASE | re.MULTILINE)
            _mod_m   = re.search(r"^CLIP_MODEL:\s*(.+)$",    block, re.IGNORECASE | re.MULTILINE)
            _cnt_m   = re.search(r"^CLIP_COUNT:\s*(.+)$",    block, re.IGNORECASE | re.MULTILINE)
            
            if _sec_m:
                try:
                    raw_sec = _sec_m.group(1).strip()
                    image["clip_seconds"] = float(re.match(r"[\d.]+", raw_sec).group())
                except (AttributeError, ValueError):
                    pass
            else:
                # Fallback: extract duration from block body (e.g., "exactly 10 seconds" or "10 seconds")
                dur_match = re.search(r"\b(?:exactly\s+)?(\d+(?:\.\d+)?)\s*seconds\b", block, re.IGNORECASE)
                if dur_match:
                    image["clip_seconds"] = float(dur_match.group(1))

            if _asp_m:
                image["clip_aspect"] = _asp_m.group(1).strip()
            else:
                # Fallback: extract aspect ratio from block body (e.g. "9:16" or "16:9")
                asp_match = re.search(r"\b(16:9|9:16)\b", block)
                if asp_match:
                    image["clip_aspect"] = asp_match.group(1)

            if _mod_m:
                image["clip_model"]  = _mod_m.group(1).strip()
            if _cnt_m:
                image["clip_count"]  = _cnt_m.group(1).strip()

        # 4. Parse or auto-calculate TIMESTAMP
        ts = re.search(r"TIMESTAMP:\s*(.+)", block)
        if ts:
            image["timestamp"] = ts.group(1).strip()
        else:
            # Auto-calculate timestamp based on accumulated seconds
            m = int(accumulated_seconds) // 60
            s = int(accumulated_seconds) % 60
            image["timestamp"] = f"{m}:{s:02d}"

        # Accumulate seconds for the next timestamp calculation
        clip_dur = 4.0  # default fallback duration
        if kind == "VIDEO":
            if "clip_seconds" in image:
                clip_dur = image["clip_seconds"]
            elif metadata.get("flow_video_duration"):
                # try parsing global override
                try:
                    clip_dur = float(re.match(r"[\d.]+", metadata["flow_video_duration"]).group())
                except Exception:
                    pass
        accumulated_seconds += clip_dur

        # 5. Parse or extract PROMPT
        prompt = re.search(r"(?:IMAGE|VIDEO)_PROMPT:\s*(.+)", block, re.DOTALL)
        if prompt:
            raw = prompt.group(1).strip()
            end_idx = raw.find("\n[")
            if end_idx != -1:
                raw = raw[:end_idx].strip()
            image["prompt"] = raw
        else:
            # Extract entire block as prompt, filtering out lines with metadata overrides
            lines = []
            for line in block.splitlines():
                line_strip = line.strip()
                # filter out metadata tags
                if re.match(
                    r"^(?:PROMPT|CLIP)_NUMBER|TIMESTAMP|SCRIPT|(?:IMAGE|VIDEO)_PROMPT|CLIP_SECONDS|CLIP_ASPECT|CLIP_MODEL|CLIP_COUNT:",
                    line_strip, re.IGNORECASE
                ):
                    continue
                lines.append(line)
            image["prompt"] = "\n".join(lines).strip()

        ts_clean = image.get("timestamp", "0-00").replace(":", "-")
        image["id"] = f"{image.get('number', '000')}_{ts_clean}"
        if image["id"] in seen_ids:
            continue
        seen_ids.add(image["id"])
        images.append(image)

    # 6. Dynamic Chapter synthesis if we have multiple media blocks with scripts
    media_scripts = [img["script"] for img in images if img.get("script")]
    if len(media_scripts) > 1 and len(chapters) <= 1:
        chapters = []
        for idx, img in enumerate(images, 1):
            if img.get("script"):
                ch_name = f"video_{idx}"
                if img.get("clip_label"):
                    ch_name = img["clip_label"].lower()
                chapters.append({
                    "number": str(idx).zfill(2),
                    "name":   ch_name,
                    "text":   img["script"],
                    "id":     f"{str(idx).zfill(2)}_{ch_name}",
                })

    return chapters, images, metadata
