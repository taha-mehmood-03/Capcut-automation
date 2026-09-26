import hashlib
import re
from pathlib import Path

try:
    import config
except ImportError:
    config = None


def parse_master_blocks(text: str) -> tuple[str, dict]:
    """Extract master style block and master character blocks from script text.

    Returns:
        master_style (str): The global style prompt to embed word-for-word in every prompt.
        character_blocks (dict): Dict of uppercase character key -> {
            'name': str,
            'alias': str,
            'aliases': list[str],
            'desc': str,
            'full_block': str,
        }
    """
    master_style = ""
    character_blocks = {}

    # 1. MASTER STYLE BLOCK
    # Matches:
    # MASTER STYLE BLOCK ...
    # ====================
    # <style text>
    style_pattern = re.compile(
        r"(?:MASTER\s+STYLE\s*(?:BLOCK)?|STYLE\s+BLOCK|GLOBAL\s+STYLE)"
        r"(?:\s*\([^)]*\))?"
        r"(?:\s*:\s*|\s*\n[=\-\s]*\n|\s*\n)"
        r"(.*?)"
        r"(?=\n[=\-]{4,}|\n(?:MASTER\s+CHARACTER|CHAPTER|BEAT|SECTION|CHANNEL|TYPE:|\Z))",
        re.DOTALL | re.IGNORECASE,
    )
    sm = style_pattern.search(text)
    if sm:
        raw_style = sm.group(1).strip()
        # Strip outer quotes if enclosed
        if (raw_style.startswith('"') and raw_style.endswith('"')) or \
           (raw_style.startswith("'") and raw_style.endswith("'")):
            raw_style = raw_style[1:-1].strip()
        paragraphs = [re.sub(r"\s+", " ", p).strip() for p in raw_style.split("\n\n") if p.strip()]
        master_style = "\n\n".join(paragraphs)

    # 2. MASTER CHARACTER BLOCKS
    char_sec_pattern = re.compile(
        r"(?:MASTER\s+CHARACTER(?:\s*(?:&|AND)\s*(?:OBJECTS?|PROPS?))?\s*(?:BLOCKS?|PROMPTS?)?|CHARACTER\s+BLOCKS?)"
        r"(?:\s*\([^)]*\))?"
        r"(?:\s*:\s*|\s*\n[=\-\s]*\n|\s*\n)"
        r"(.*?)"
        r"(?=\n[=\-]{4,}|\n(?:MASTER\s+STYLE|CHAPTER|BEAT|SECTION|CHANNEL|TYPE:|\Z))",
        re.DOTALL | re.IGNORECASE,
    )
    cm = char_sec_pattern.search(text)
    if cm:
        sec = cm.group(1).strip()
        entries = re.split(r"\n\s*\n+", sec)
        for entry in entries:
            entry = entry.strip()
            if not entry:
                continue

            # Strip leading markdown bold (**) from the whole entry line before matching
            # e.g. "**RASHEED** — A South Asian man..." → "RASHEED — A South Asian man..."
            entry_clean = re.sub(r"^\*{1,2}", "", entry).strip()
            entry_clean = re.sub(r"\*{1,2}\s*(?=[—–\-:])", "", entry_clean).strip()

            # Case A: NAME (alias) — "desc" or NAME: "desc" or NAME - "desc"
            m_char = re.match(
                r"^([^—\-\:\n\[\]]+?)(?:\s*\(([^)]+)\))?\s*(?:[—–\-:]|—)\s*[\"\'']?(.*?)[\"\'']?$",
                entry_clean, re.DOTALL
            )
            if m_char:
                main_name = m_char.group(1).strip()
                alias_raw = m_char.group(2).strip() if m_char.group(2) else ""
                desc = m_char.group(3).strip()
                if (desc.startswith('"') and desc.endswith('"')) or (desc.startswith("'") and desc.endswith("'")):
                    desc = desc[1:-1].strip()
                desc = re.sub(r"\s+", " ", desc).strip()

                # Strip any residual markdown bold/italic markers from the name
                main_name = re.sub(r"^\*{1,2}|\*{1,2}$", "", main_name).strip()

                # Skip entries that are clearly not character names:
                #  - Too long (> 4 words usually means a sentence slipped in)
                #  - Known non-character heading words
                _NON_CHAR_KEYWORDS = {
                    "ALT", "OPTIONS", "TITLE", "DESCRIPTION", "SEO", "TAGS",
                    "CHAPTER", "SECTION", "BEAT", "NOTE", "STYLE", "FORMAT",
                    "RUNTIME", "EXPORT", "DURATION", "CHANNEL", "YOUTUBE",
                }
                _name_words = main_name.split()
                if not main_name or len(main_name) > 60:
                    continue
                if len(_name_words) > 4:
                    continue
                if any(w.upper() in _NON_CHAR_KEYWORDS for w in _name_words):
                    continue

                aliases = []
                if alias_raw:
                    aliases.append(alias_raw)
                    if alias_raw.lower().startswith("the "):
                        aliases.append(alias_raw[4:].strip())
                name_parts = main_name.split()
                for p in name_parts:
                    if len(p) >= 4 and p.upper() not in ["WITH", "FROM", "THAT"]:
                        aliases.append(p)

                character_blocks[main_name.upper()] = {
                    "name": main_name,
                    "alias": alias_raw,
                    "aliases": list(set(aliases)),
                    "desc": desc,
                    "full_block": f"{main_name} — {desc}",
                }
                continue

            # Case B: [NAME (alias)]\ndesc or [NAME]\ndesc
            m_bracket = re.match(r"^\[([^\]]+)\]\s*(.*)$", entry, re.DOTALL)
            if m_bracket:
                header = m_bracket.group(1).strip()
                desc = m_bracket.group(2).strip()
                if (desc.startswith('"') and desc.endswith('"')) or (desc.startswith("'") and desc.endswith("'")):
                    desc = desc[1:-1].strip()
                desc = re.sub(r"\s+", " ", desc).strip()

                m_alias = re.match(r"^([^(]+)(?:\s*\(([^)]+)\))?", header)
                main_name = m_alias.group(1).strip() if m_alias else header
                alias_raw = m_alias.group(2).strip() if (m_alias and m_alias.group(2)) else ""

                aliases = []
                if alias_raw:
                    aliases.append(alias_raw)
                    if alias_raw.lower().startswith("the "):
                        aliases.append(alias_raw[4:].strip())
                name_parts = main_name.split()
                for p in name_parts:
                    if len(p) >= 4:
                        aliases.append(p)

                character_blocks[main_name.upper()] = {
                    "name": main_name,
                    "alias": alias_raw,
                    "aliases": list(set(aliases)),
                    "desc": desc,
                    "full_block": f"{main_name} — {desc}",
                }

    return master_style, character_blocks


# Known structured prompt token keys (bracketed labels used inside PROMPT lines)
_STRUCTURED_PROMPT_KEYS = [
    "SUBJECTS", "SUBJECT", "CHARACTERS", "CHARACTER",
    "ATTIRE", "WARDROBE", "COSTUME",
    "CAMERA", "SHOT", "FRAMING",
    "APERTURE", "DEPTH",
    "LIGHTING", "LIGHT",
    "COMPOSITION",
    "FOREGROUND", "MIDGROUND", "BACKGROUND",
    "ATMOSPHERE", "MOOD", "TONE",
    "MOTION", "ACTION",
    "SAFETY",
]


def parse_structured_prompt(prompt: str) -> dict:
    """Parse a structured prompt that uses [KEY]: value notation into a dict.

    Handles formats like:
      [MASTER STYLE BLOCK]. [SUBJECTS]: foo. [CAMERA]: bar. ...

    Returns a dict with:
      'raw': original prompt text
      'components': {KEY: value} for each [KEY]: token found
      'has_structured_keys': bool
    """
    components = {}
    if not prompt:
        return {"raw": prompt, "components": {}, "has_structured_keys": False}

    # Match [KEY]: value up to the next [KEY]: or end of string
    # Also handle "[KEY]: value." (period-terminated) entries
    pattern = re.compile(
        r"\[([A-Z][A-Z0-9 _/]+?)\]\s*:?\s*(.*?)(?=\s*\[[A-Z][A-Z0-9 _/]+?\]|$)",
        re.IGNORECASE | re.DOTALL,
    )
    for m in pattern.finditer(prompt):
        key = m.group(1).strip().upper()
        val = m.group(2).strip().rstrip(". ")
        # Only capture known semantic keys (skip [MASTER STYLE BLOCK] itself as a key)
        known_upper = [k.upper() for k in _STRUCTURED_PROMPT_KEYS]
        if key in known_upper or any(key.startswith(k) for k in known_upper):
            if val:
                components[key] = val

    return {
        "raw": prompt,
        "components": components,
        "has_structured_keys": bool(components),
    }


def enrich_prompt(
    prompt: str,
    script: str = "",
    dialogue: str = "",
    master_style: str = "",
    character_blocks: dict = None,
    speaker: str = "",
) -> str:
    """Enriches a prompt by:
    1. Substituting [MASTER STYLE BLOCK] placeholder with the actual master style text.
    2. Substituting [CHARACTER_NAME] placeholders with character description blocks.
    3. Embedding full master style + relevant character block(s) if not already present.
    """
    prompt = (prompt or "").strip()
    if not master_style and not character_blocks:
        return prompt

    character_blocks = character_blocks or {}

    # ── Step 1: Resolve [MASTER STYLE BLOCK] placeholder ─────────────────────
    # Replace literal [MASTER STYLE BLOCK] / [MASTER STYLE] token with the real text.
    if master_style:
        prompt = re.sub(
            r"\[MASTER\s+STYLE(?:\s+BLOCK)?\]\.?",
            master_style.rstrip(".") + ".",
            prompt,
            flags=re.IGNORECASE,
        )

    # ── Step 2: Resolve [CHARACTER_NAME] placeholders ─────────────────────────
    # e.g. [RASHEED], [YAQUB] → the character's full description block.
    # Only replace tokens whose entire content matches a known character key.
    for ckey, cdata in character_blocks.items():
        char_token_pattern = re.compile(
            r"\[" + re.escape(cdata["name"]) + r"\]",
            re.IGNORECASE,
        )
        if char_token_pattern.search(prompt):
            prompt = char_token_pattern.sub(cdata["desc"], prompt)

    # ── Step 3: Check if style block is already in the prompt (after subs) ────
    has_style = False
    if master_style:
        style_clean = re.sub(r"[^a-zA-Z0-9]+", "", master_style.lower())[:35]
        prompt_clean = re.sub(r"[^a-zA-Z0-9]+", "", prompt.lower())
        if style_clean and style_clean in prompt_clean:
            has_style = True

    # ── Step 4: Determine which characters still need embedding ───────────────
    combined_search_text = f"{prompt} {script} {dialogue} {speaker}"
    chars_to_add = []
    for ckey, cdata in character_blocks.items():
        cname = cdata["name"]
        is_featured = False
        if re.search(r"\b" + re.escape(cname) + r"\b", combined_search_text, re.IGNORECASE):
            is_featured = True
        if not is_featured:
            for al in cdata.get("aliases", []):
                if re.search(r"\b" + re.escape(al) + r"\b", combined_search_text, re.IGNORECASE):
                    is_featured = True
                    break

        if is_featured:
            desc_clean = re.sub(r"[^a-zA-Z0-9]+", "", cdata["desc"].lower())[:35]
            prompt_clean = re.sub(r"[^a-zA-Z0-9]+", "", prompt.lower())
            if not desc_clean or desc_clean not in prompt_clean:
                chars_to_add.append(cdata)

    # Format characters block
    char_block_str = ""
    if chars_to_add:
        if len(chars_to_add) == 1:
            char_block_str = f"CHARACTER: {chars_to_add[0]['name']} — {chars_to_add[0]['desc']}"
        else:
            char_block_str = "CHARACTERS:\n" + "\n".join(f"{c['name']} — {c['desc']}" for c in chars_to_add)

    # ── Step 5: Assemble final prompt ─────────────────────────────────────────
    # If style already present (either verbatim or via placeholder substitution),
    # just append missing character blocks.
    if has_style:
        if char_block_str:
            return f"{prompt}\n\n{char_block_str}"
        return prompt

    # Style block not yet present: prepend it + characters before the scene desc.
    parts = []
    if master_style:
        parts.append(master_style)
    if char_block_str:
        parts.append(char_block_str)
    if prompt:
        parts.append(prompt)

    return "\n\n".join(parts)


def parse_input_file(filepath):
    # utf-8-sig automatically strips the UTF-8 BOM (\ufeff) if present,
    # so ^ multiline anchors work correctly on all editors' output.
    text = Path(filepath).read_text(encoding="utf-8-sig")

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

    # If still no title: check line 2 for a quoted episode title.
    # e.g. line 1 = "KAHANIYAN — CHANNEL EPISODE PACKAGE"
    #      line 2 = '"TEEN RAAHI AUR EK AAZMAISH"'
    if "video_title" not in metadata and len(lines) > 1:
        second = lines[1].strip()
        quoted_m = re.match(r'^["\u201c\u2018](.+)["\u201d\u2019]$', second)
        if quoted_m:
            metadata["video_title"] = quoted_m.group(1).strip()

    # ── Channel ────────────────────────────────────────────────────────────────
    # 1. Explicit CHANNEL: or CHANNEL_NAME: key (always wins).
    # 2. Header-line regex e.g. "THE ABYSS REPORT — EPISODE COMPLETE PACKAGE"
    # 3. "Subscribe to <Channel Name>" anywhere in the body.
    # 4. Filename clues.
    channel_match = re.search(
        r"^(?:CHANNEL|CHANNEL_NAME):\s*(.+)", text, re.IGNORECASE | re.MULTILINE
    )
    if channel_match:
        raw_channel = channel_match.group(1).strip()
        raw_channel = re.split(r"\s*\|\s*", raw_channel)[0].strip()
        metadata["channel"] = raw_channel
    else:
        # Header line pattern:
        #   "THE ABYSS REPORT — EPISODE COMPLETE PACKAGE"  (— EPISODE)
        #   "KAHANIYAN — CHANNEL EPISODE PACKAGE"           (— CHANNEL)
        header_chan = re.search(
            r"^(?:[^\w\s]*\s*)?([A-Za-z0-9 &']+?)\s*[-–—]+\s*(?:EPISODE|SHORT|EP|CHANNEL)",
            lines[0] if lines else "", re.IGNORECASE
        )
        if header_chan:
            metadata["channel"] = header_chan.group(1).strip()
        else:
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
        re.search(r"TOTAL_MINUTES:\s*(.+)",   text, re.IGNORECASE) or
        re.search(r"~(\d+[\d:]*)\s*minutes?",  text, re.IGNORECASE) or
        re.search(r"~(\d+[\d:]*)\s*runtime",   text, re.IGNORECASE)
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

    # ── Voice / Audio Profile ──────────────────────────────────────────────────
    vp_match = re.search(r"\[(?:VOICE|AUDIO)_PROFILE\]\s*(.*?)\s*\[(?:VOICE|AUDIO)_PROFILE_END\]", text, re.IGNORECASE | re.DOTALL)
    if not vp_match:
        vp_match = re.search(r"^(?:VOICE_PROFILE|AUDIO_PROFILE):\s*(.*?)(?=\n[A-Z0-9_]+:|\n\[|\n###|\Z)", text, re.IGNORECASE | re.DOTALL | re.MULTILINE)
    if not vp_match:
        vp_match = re.search(r"(ADVANCED URDU CINEMATIC STORYTELLER\s*[—–-]\s*VOICE PROFILE.*?)(?=\n###|\n\[|\Z)", text, re.IGNORECASE | re.DOTALL)
    if vp_match:
        metadata["voice_profile"] = vp_match.group(1).strip()
    else:
        metadata["voice_profile"] = getattr(config, "VOICE_PROFILE_PROMPT", "")

    # ── Per-episode Google Flow video overrides ────────────────────────────────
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

    # ── Master Style & Master Character Blocks ─────────────────────────────────
    master_style, master_character_blocks = parse_master_blocks(text)
    metadata["master_style"] = master_style
    metadata["master_character_blocks"] = master_character_blocks

    # ── Episode number / slug ──────────────────────────────────────────────────
    # Priority 1: explicit EPISODE_ID: <slug> key (strongest override)
    ep_id_match = re.search(r"^EPISODE_ID:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
    # Priority 2: EPISODE: <word-or-number> on its own line e.g. "EPISODE: COMPLETE"
    ep_word_match = re.search(r"^EPISODE:\s*([A-Za-z0-9_\-]+)\s*$", text, re.IGNORECASE | re.MULTILINE)
    # Priority 3: header line e.g. "🐍 THE ABYSS REPORT — EPISODE COMPLETE PACKAGE"
    header_ep_match = re.search(r"EPISODE\s+([A-Za-z0-9_\-]+)", lines[0] if lines else "", re.IGNORECASE)
    # Priority 4: legacy inline "EPISODE 5" / "EP12" / "SHORT #1"
    ep_num_match = (
        re.search(r"EPISODE\s+(\d+)", text, re.IGNORECASE) or
        re.search(r"\bEP\s*(\d+)",    text, re.IGNORECASE) or
        re.search(r"SHORT\s*#?\s*(\d+)", text, re.IGNORECASE)
    )

    if ep_id_match:
        _raw = ep_id_match.group(1).strip()
        metadata["episode"] = re.sub(r"[^a-zA-Z0-9_\-]", "_", _raw).strip("_") or "ep"
    elif ep_word_match:
        _raw = ep_word_match.group(1).strip()
        metadata["episode"] = re.sub(r"[^a-zA-Z0-9_\-]", "_", _raw).strip("_") or "ep"
    elif header_ep_match:
        _raw = header_ep_match.group(1).strip()
        # Discard generic suffix words that are not real episode identifiers
        _raw = re.sub(r"^(?:PACKAGE|COMPLETE|FULL|PILOT)$", "", _raw, flags=re.IGNORECASE).strip()
        _raw = re.sub(r"\s+PACKAGE$", "", _raw, flags=re.IGNORECASE).strip()
        if _raw:
            metadata["episode"] = re.sub(r"[^a-zA-Z0-9_\-]", "_", _raw).strip("_") or "ep"
        # else fall through to ep_num_match / MD5
    if "episode" not in metadata and ep_num_match:
        metadata["episode"] = ep_num_match.group(1)
    elif "episode" not in metadata:
        # No explicit id → stable MD5 from content
        metadata["episode"] = hashlib.md5(text.encode("utf-8")).hexdigest()[:8]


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
                chapter_text.find("[VIDEO_START]"),
                chapter_text.find("[BEAT_START]"),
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
            for sentinel in ("===", "\nSECTION", "[IMAGE_START]", "[VIDEO_START]", "[BEAT_START]", "[CHAPTER_START]"):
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
            for sentinel in ("[IMAGE_START]", "[VIDEO_START]", "[BEAT_START]", "[CHAPTER_START]", "\n==="):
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
    # Fallback 5 (chapters + images): Pipe-delimited beat format
    # ─────────────────────────────────────────────────────────────────────────
    # Handles input files structured as:
    #
    #   BEAT N | TYPE: VIDEO_CLIP (NARRATION) | DURATION: 8s
    #   SCRIPT (Narrator): "Narration text here."
    #   PROMPT: Painterly digital illustration...
    #
    # Also handles:
    #   CHANNEL INTRO CARD (TYPE: VIDEO_CLIP) before Beat 1
    #   TYPE parentheticals: VIDEO_CLIP (NARRATION), DIALOGUE_CLIP (VIDEO)
    #   Duration variants:  "8s", "6s", "hold ~4s"
    #   CHAPTER N — Name   divider lines between beats (used for chapter grouping)
    # ══════════════════════════════════════════════════════════════════════════

    # Beat header pattern handles several format variants:
    #   Plain:    BEAT 1 | TYPE: VIDEO_CLIP (NARRATION) | DURATION: 8s
    #   Markdown: **BEAT 1 | TYPE: VIDEO_CLIP (NARRATION) | DURATION: 8s**
    #   Intro:    CHANNEL INTRO CARD | TYPE: VIDEO_CLIP | DURATION: 6s
    #   Image:    BEAT 5 | TYPE: IMAGE
    #   Markdown Image: **BEAT 5 | TYPE: IMAGE**
    _BEAT_HDR_RE = re.compile(
        r"^\*{0,2}(?:BEAT\s+(\d+)|CHANNEL\s+INTRO\s+CARD)\s*\|\s*TYPE:\s*([^|\n*]+?)(?:\s*\|\s*DURATION:\s*([^\n*\r]+?))?\s*\*{0,2}\s*$",
        re.IGNORECASE | re.MULTILINE,
    )
    _beat_matches = list(_BEAT_HDR_RE.finditer(text))

    # Only activate this fallback when beat headers are present AND the existing
    # tag-block media extraction will find nothing (no [X_START] tags).
    _has_beat_fmt = bool(_beat_matches) and not re.search(
        r"\[(IMAGE|VIDEO|BEAT|CLIP|PROMPT)_START\]", text, re.IGNORECASE
    )

    if _has_beat_fmt:
        _beat_images  = []
        _beat_seen    = set()
        _accumulated  = 0.0

        def _parse_beat_duration(raw: str) -> float:
            """Convert '8s', '6s', 'hold ~4s', '4' → float seconds."""
            m = re.search(r"([\d.]+)", raw)
            return float(m.group(1)) if m else 4.0

        def _strip_speaker_label(raw: str) -> str:
            """Remove speaker tag from SCRIPT value.
            'SCRIPT (Narrator): "text"'  → 'text'
            'SCRIPT (Rasheed, speaking directly): text' → 'text'
            After the outer SCRIPT key is stripped, this cleans the rest.
            """
            # Remove optional (Speaker, notes): prefix
            cleaned = re.sub(r"^\s*\([^)]*\)\s*:\s*", "", raw).strip()
            # Unwrap surrounding quotes
            if cleaned and cleaned[0] in ('"', '\u201c', '\u2018', "'"):
                end_char = {'"': '"', '\u201c': '\u201d', '\u2018': '\u2019', "'": "'"}[cleaned[0]]
                end_idx = cleaned.find(end_char, 1)
                if end_idx != -1:
                    cleaned = cleaned[1:end_idx]
                else:
                    cleaned = cleaned[1:]
            return cleaned.strip()

        # Build (beat_num_str, chapter_name) lookup by finding which CHAPTER
        # divider precedes each beat in the document.
        # Handles both plain and markdown-header variants:
        #   CHAPTER 3 — KHAZANA MILTA HAI
        #   ### CHAPTER 3 — KHAZANA MILTA HAI
        #   ======= CHAPTER 3 — ... ======= (inside === divider blocks)
        _chap_dividers = list(re.finditer(
            r"^(?:[#=\s]*)?CHAPTER\s+(\d+)\s*[-–—]\s*([^\n(#=]+)",
            text, re.IGNORECASE | re.MULTILINE
        ))

        def _chapter_for_pos(pos: int) -> tuple:
            """Return (num_str, name_slug) for the chapter whose divider
            immediately precedes document position `pos`."""
            chap_num, chap_name = "00", "intro"
            for cm in _chap_dividers:
                if cm.start() <= pos:
                    chap_num  = cm.group(1).strip().zfill(2)
                    chap_name = re.sub(
                        r"[^a-z0-9]+", "_",
                        cm.group(2).strip().lower()
                    ).strip("_")
                else:
                    break
            return chap_num, chap_name

        for _bi, _bm in enumerate(_beat_matches):
            _full_hdr  = _bm.group(0)
            _beat_num  = _bm.group(1)   # None for CHANNEL INTRO CARD
            _type_raw  = _bm.group(2).strip()
            _dur_raw   = _bm.group(3).strip() if _bm.group(3) else ""

            # Determine beat number string
            if _beat_num is None:
                _num_str = "0"   # CHANNEL INTRO CARD → beat 0
            else:
                _num_str = str(int(_beat_num))

            # Body window: from after this header to start of next header (or EOF)
            _body_start = _bm.end()
            _body_end   = _beat_matches[_bi + 1].start() if _bi + 1 < len(_beat_matches) else len(text)
            _body       = text[_body_start:_body_end]

            # Determine media type — strip parenthetical first
            _type_core = re.sub(r"\s*\([^)]*\)", "", _type_raw).strip().upper()
            _is_video  = _type_core in ("VIDEO_CLIP", "DIALOGUE_CLIP", "VIDEO", "CLIP") or \
                         "VIDEO" in _type_core or "CLIP" in _type_core
            _media_type = "video" if _is_video else "image"

            # Duration
            _clip_sec = _parse_beat_duration(_dur_raw)

            # SCRIPT — find SCRIPT key then strip speaker label
            _script_val = ""
            _script_m = re.search(
                r"^SCRIPT(?:\s*\([^)]*\))?\s*:\s*",
                _body, re.IGNORECASE | re.MULTILINE
            )
            if _script_m:
                _after_script = _body[_script_m.end():].strip()
                # Collect until blank line or next keyword
                _sv_lines = []
                for _sl in _after_script.splitlines():
                    _sl_s = _sl.strip()
                    if not _sl_s:
                        break
                    if re.match(
                        r"^(?:PROMPT|BEAT|CHAPTER|======)",
                        _sl_s, re.IGNORECASE
                    ):
                        break
                    _sv_lines.append(_sl_s)
                _raw_script = " ".join(_sv_lines).strip()
                _speaker = ""
                _sp_m = re.search(r"^\s*\(([^,)]+)", _raw_script)
                if _sp_m:
                    _speaker = _sp_m.group(1).strip()
                # The speaker label sits BEFORE the quoted text in the joined line;
                # strip it. Pattern: optional (Speaker...): at start.
                _script_val = _strip_speaker_label(_raw_script)
                _script_val = re.sub(r"\s+", " ", _script_val).strip()

            # PROMPT — everything from PROMPT: to blank line or next beat keyword
            _prompt_val = ""
            _prompt_m = re.search(
                r"^PROMPT:\s*", _body, re.IGNORECASE | re.MULTILINE
            )
            if _prompt_m:
                _after_prompt = _body[_prompt_m.end():].strip()
                _pv_lines = []
                for _pl in _after_prompt.splitlines():
                    _pl_s = _pl.strip()
                    if not _pl_s:
                        break
                    if re.match(
                        r"^(?:BEAT\s+\d+|CHANNEL\s+INTRO|CHAPTER|======)",
                        _pl_s, re.IGNORECASE
                    ):
                        break
                    _pv_lines.append(_pl_s)
                _prompt_val = " ".join(_pv_lines).strip()

            # Timestamp from accumulated duration
            _ts_m = int(_accumulated) // 60
            _ts_s = int(_accumulated) % 60
            _timestamp = f"{_ts_m}:{_ts_s:02d}"
            _accumulated += _clip_sec

            # Parse structured prompt components [KEY]: value
            _prompt_components = parse_structured_prompt(_prompt_val)

            _beat_img = {
                "number":     _num_str,
                "media_type": _media_type,
                "beat_type":  _type_core,   # e.g. VIDEO_CLIP, IMAGE, DIALOGUE_CLIP
                "beat_type_full": _type_raw, # original with parenthetical e.g. VIDEO_CLIP (NARRATION)
                "script":     _script_val,
                "prompt":     _prompt_val,
                "prompt_components": _prompt_components["components"],
                "has_structured_prompt": _prompt_components["has_structured_keys"],
                "clip_seconds": _clip_sec,
                "timestamp":  _timestamp,
                "id":         f"{_num_str}_{_timestamp.replace(':', '-')}",
                "speaker":    _speaker,
            }

            # DIALOGUE_CLIP: the character speaks their own line INSIDE the
            # generated video clip.  The narrator (TTS) is SILENT during this
            # beat.  Store the spoken line in 'dialogue' for reference/prompting,
            # blank 'script' so the voice + alignment pipeline skips it:
            #   voice_node  → no chapter text contribution
            #   align_node  → fixed-duration silent gap, not a narration anchor
            if _type_core == "DIALOGUE_CLIP":
                _beat_img["dialogue"]          = _script_val
                _beat_img["script"]            = ""
                _beat_img["is_dialogue_clip"]  = True

            # Aspect from PROMPT (look for 16:9 / 9:16)
            _asp = re.search(r"\b(16:9|9:16)\b", _prompt_val)
            if _asp:
                _beat_img["clip_aspect"] = _asp.group(1)

            if _beat_img["id"] not in _beat_seen:
                _beat_seen.add(_beat_img["id"])
                _beat_images.append(_beat_img)

        # Build chapters from beat SCRIPT lines grouped by chapter divider,
        # but only if Fallbacks 1-4 produced nothing.
        # Always rebuild chapter text from beats when the beat format is active.
        # Fallback 2 already collected the CHAPTER N — Name dividers as chapters
        # but with empty text bodies (because the body between dividers is raw
        # beat blocks, not narration prose).  Replace those empty bodies here.
        if _chap_dividers:
            # Map each chapter divider to the beats whose headers fall between
            # this divider and the next. Same regex as above for consistency.
            _chap_beat_scripts: dict[str, list] = {}
            _chap_order = []
            for _ci, _cm in enumerate(_chap_dividers):
                _cn  = _cm.group(1).strip().zfill(2)
                _cns = re.sub(
                    r"[^a-z0-9]+", "_",
                    _cm.group(2).strip().lower()
                ).strip("_")
                _cid = f"{_cn}_{_cns}"
                _chap_beat_scripts[_cid] = []
                _chap_order.append((_cn, _cns, _cid, _cm.start()))

            for _bimg in _beat_images:
                # Find which chapter owns this beat by position in _beat_matches
                _bn = _bimg["number"]
                _bpos = None
                for _bm2 in _beat_matches:
                    _n2 = _bm2.group(1)
                    if _n2 is not None and str(int(_n2)) == _bn:
                        _bpos = _bm2.start()
                        break
                if _bpos is None:
                    continue
                # Find owning chapter
                _owner_cid = _chap_order[0][2] if _chap_order else None
                for _co in _chap_order:
                    if _co[3] <= _bpos:
                        _owner_cid = _co[2]
                    else:
                        break
                # DIALOGUE_CLIP beats have no narration — exclude from TTS chapter text
                if _owner_cid and _bimg.get("script") and not _bimg.get("is_dialogue_clip"):
                    _chap_beat_scripts[_owner_cid].append(_bimg["script"])

            chapters = []   # replace Fallback 2's empty-body entries
            for _cn, _cns, _cid, _ in _chap_order:
                _body_text = " ".join(_chap_beat_scripts.get(_cid, []))
                chapters.append({
                    "number": _cn,
                    "name":   _cns,
                    "text":   _body_text,
                    "id":     _cid,
                })

        # If still no chapters (e.g. no CHAPTER dividers in file), make one
        if not chapters and _beat_images:
            _all_scripts = " ".join(b["script"] for b in _beat_images if b.get("script"))
            _slug = re.sub(r"[^a-z0-9]+", "_",
                           metadata.get("video_title", "episode").lower()).strip("_")[:40]
            chapters.append({
                "number": "01",
                "name":   _slug,
                "text":   _all_scripts,
                "id":     f"01_{_slug}",
            })

    # ══════════════════════════════════════════════════════════════════════════
    # Media extraction — [IMAGE_START]…[IMAGE_END] and [VIDEO_START]…[VIDEO_END]
    # tag blocks, kept in document order in a single list. VIDEO blocks carry a
    # VIDEO_PROMPT and become 8s Flow video clips; everything else downstream
    # (alignment by number + SCRIPT, edit-plan counts) treats both kinds alike.
    # ══════════════════════════════════════════════════════════════════════════
    images = []
    image_blocks = list(re.finditer(
        r"\[(IMAGE|VIDEO|BEAT|CLIP|PROMPT)_START\](.*?)\[\1_END\]", text, re.DOTALL
    ))
    seen_ids = set()
    video_count = 0
    image_count = 0
    accumulated_seconds = 0.0

    for idx, match in enumerate(image_blocks):
        tag_kind = match.group(1).upper()
        block = match.group(2)
        start_idx = match.start()

        # Determine media type (video vs image)
        type_m = re.search(r"TYPE:\s*([A-Za-z0-9_\-]+)", block, re.IGNORECASE)
        type_val = type_m.group(1).upper() if type_m else ""
        is_video = (tag_kind == "VIDEO") or ("VIDEO" in type_val) or ("CLIP" in type_val)
        kind = "VIDEO" if is_video else "IMAGE"
        image = {"media_type": "video" if is_video else "image"}

        # 1. Parse or auto-assign CLIP/PROMPT Number
        num = (
            re.search(r"#(?:0*)(\d+)", block) or
            re.search(r"(?:PROMPT_NUMBER|CLIP_NUMBER|BEAT_NUMBER|NUMBER):\s*([^\n]+)", block, re.IGNORECASE)
        )
        if num:
            raw_num = num.group(1).strip()
            digits_only = re.sub(r"\D", "", raw_num)
            if digits_only and raw_num.isdigit():
                raw_num = str(int(digits_only))
        else:
            if is_video:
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
        script_m = re.search(r"SCRIPT:\s*", block)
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
                    if re.match(r"^(?:PROMPT_NUMBER|CLIP_NUMBER|BEAT_NUMBER|TIMESTAMP|TIME|DURATION|TYPE|CLIP_SECONDS|CLIP_ASPECT|CLIP_MODEL|CLIP_COUNT|IMAGE_PROMPT|VIDEO_PROMPT|PROMPT):", line_strip, re.IGNORECASE):
                        break
                    val_lines.append(line_strip)
                script_val = " ".join(val_lines).strip()
            image["script"] = re.sub(r"\s+", " ", script_val)
        else:
            # Look backward for SCRIPT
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
                        if re.match(r"^(?:SECTION|CHAPTER|\[IMAGE_START|\[VIDEO_START|\[BEAT_START|PROMPT_NUMBER|CLIP_NUMBER|TIMESTAMP):", line_strip, re.IGNORECASE):
                            break
                        val_lines.append(line_strip)
                    script_val = " ".join(val_lines).strip()
                image["script"] = re.sub(r"\s+", " ", script_val)
            else:
                image["script"] = ""

        # 3. Parse overrides / duration
        _sec_m = (
            re.search(r"^CLIP_SECONDS:\s*(.+)$",  block, re.IGNORECASE | re.MULTILINE) or
            re.search(r"DURATION:\s*(\d+(?:\.\d+)?)\s*s?", block, re.IGNORECASE)
        )
        _asp_m   = re.search(r"^CLIP_ASPECT:\s*(.+)$",   block, re.IGNORECASE | re.MULTILINE)
        _mod_m   = re.search(r"^CLIP_MODEL:\s*(.+)$",    block, re.IGNORECASE | re.MULTILINE)
        _cnt_m   = re.search(r"^CLIP_COUNT:\s*(.+)$",    block, re.IGNORECASE | re.MULTILINE)
        
        if _sec_m:
            try:
                raw_sec = _sec_m.group(1).strip()
                image["clip_seconds"] = float(re.match(r"[\d.]+", raw_sec).group())
            except (AttributeError, ValueError):
                pass
        elif is_video:
            dur_match = re.search(r"\b(?:exactly\s+)?(\d+(?:\.\d+)?)\s*seconds\b", block, re.IGNORECASE)
            if dur_match:
                image["clip_seconds"] = float(dur_match.group(1))

        if _asp_m:
            image["clip_aspect"] = _asp_m.group(1).strip()
        elif is_video:
            asp_match = re.search(r"\b(16:9|9:16)\b", block)
            if asp_match:
                image["clip_aspect"] = asp_match.group(1)

        if _mod_m:
            image["clip_model"]  = _mod_m.group(1).strip()
        if _cnt_m:
            image["clip_count"]  = _cnt_m.group(1).strip()

        # 4. Parse or auto-calculate TIMESTAMP
        ts = (
            re.search(r"TIMESTAMP:\s*(.+)", block, re.IGNORECASE) or
            re.search(r"TIME:\s*(\d+:\d{2}(?:\.\d+)?)(?:-\d+:\d{2}(?:\.\d+)?)?", block, re.IGNORECASE)
        )
        if ts:
            image["timestamp"] = ts.group(1).strip()
        else:
            m = int(accumulated_seconds) // 60
            s = int(accumulated_seconds) % 60
            image["timestamp"] = f"{m}:{s:02d}"

        # Accumulate seconds for next timestamp calculation
        clip_dur = image.get("clip_seconds", 4.0)
        accumulated_seconds += clip_dur

        # 5. Parse or extract PROMPT
        prompt = re.search(r"(?:IMAGE_PROMPT|VIDEO_PROMPT|PROMPT):\s*(.+)", block, re.DOTALL | re.IGNORECASE)
        if prompt:
            raw = prompt.group(1).strip()
            end_idx = raw.find("\n[")
            if end_idx != -1:
                raw = raw[:end_idx].strip()
            image["prompt"] = raw
        else:
            lines = []
            for line in block.splitlines():
                line_strip = line.strip()
                if re.match(
                    r"^(?:PROMPT|CLIP|BEAT)_NUMBER|TIMESTAMP|TIME|DURATION|TYPE|SCRIPT|(?:IMAGE|VIDEO|BEAT)_PROMPT|CLIP_SECONDS|CLIP_ASPECT|CLIP_MODEL|CLIP_COUNT:|#\d+",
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

    # If Fallback 5 ran and produced beats, use those as the images list
    # (only when the standard tag-block extraction found nothing).
    if _has_beat_fmt and not images:
        images = _beat_images

    # ── Master Blocks Prompt Enrichment ────────────────────────────────────────
    # For each beat:
    #  1. Substitute [MASTER STYLE BLOCK] placeholder → actual style text.
    #  2. Substitute [CHARACTER_NAME] placeholders → character desc.
    #  3. Embed full master style + character blocks if not already present.
    #  4. Re-parse structured components from the enriched prompt.
    if master_style or master_character_blocks:
        for img in images:
            enriched = enrich_prompt(
                prompt=img.get("prompt", ""),
                script=img.get("script", ""),
                dialogue=img.get("dialogue", ""),
                master_style=master_style,
                character_blocks=master_character_blocks,
                speaker=img.get("speaker", ""),
            )
            img["prompt"] = enriched
            # Re-parse structured keys from the final enriched prompt
            parsed_struct = parse_structured_prompt(enriched)
            img["prompt_components"] = parsed_struct["components"]
            img["has_structured_prompt"] = parsed_struct["has_structured_keys"]
            img["master_style"] = master_style
            img["master_character_blocks"] = master_character_blocks

    return chapters, images, metadata
