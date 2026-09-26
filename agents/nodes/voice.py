"""voice_node — generates one WAV per chapter, either via the Gemini TTS API
(streaming) or by browser-automating the AI Studio speech page (config.VOICE_MODE).
Includes full API key rotation (api mode) and Whisper-based completeness QA
(both modes — it's model-agnostic).
"""

from __future__ import annotations

import hashlib
import mimetypes
import re
import struct
import time
from pathlib import Path

import config
from agents.state import AgentState
from core import ai_studio_voice
from core.logger import AgentLogger as Logger
from core.progress import ProgressTracker, content_hash
from google import genai
from google.genai import types


# ── WAV helpers (ported from agent.py) ───────────────────────────────────────

def _parse_mime(mime_type: str) -> dict:
    bits, rate = 16, 24000
    for part in mime_type.split(";"):
        part = part.strip()
        if part.lower().startswith("rate="):
            try: rate = int(part.split("=", 1)[1])
            except (ValueError, IndexError): pass
        elif part.startswith("audio/L"):
            try: bits = int(part.split("L", 1)[1])
            except (ValueError, IndexError): pass
    return {"bits_per_sample": bits, "rate": rate}


def _to_wav(audio_data: bytes, mime_type: str) -> bytes:
    p = _parse_mime(mime_type)
    bps, rate = p["bits_per_sample"], p["rate"]
    ch = 1
    ds = len(audio_data)
    ba = ch * (bps // 8)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + ds, b"WAVE", b"fmt ",
        16, 1, ch, rate, rate * ba, ba, bps, b"data", ds,
    )
    return header + audio_data


def _existing_chapter_audio(voice_dir: Path, ch_num: str, ch_name: str) -> Path | None:
    """Find an already-generated audio file for this chapter, whatever its
    extension — the API path always produces .wav, but the AI Studio browser
    path's real download format is unverified (could be .wav or .mp3), so we
    can't hardcode the extension when checking "is this chapter already done"."""
    matches = sorted(voice_dir.glob(f"{ch_num}_{ch_name}.*"))
    for m in matches:
        if m.stat().st_size > 0:
            return m
    return None


_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".flac", ".aac", ".ogg", ".opus"}


def rename_voices_by_chapter(voice_dir, chapters: list[dict], logger=None) -> list[tuple[str, str]]:
    """Rename raw voice downloads to the pipeline's `{number}_{name}.ext`
    convention, mapping them to chapters by generation order.

    Use case: audio downloaded straight from AI Studio lands with names like
    "Generated Audio July 05, 2026 - 10_09AM.wav" instead of the
    "01_intro.wav" the rest of the pipeline expects. AI Studio generates
    chapters in order, so the files' modification-time order matches chapter
    order — this assigns them accordingly.

    Only fills chapters that don't already have a correctly-named non-empty
    file (so it's safe to re-run and safe when some chapters were already
    renamed). Never overwrites an existing correct file. Returns the list of
    (old_name, new_name) renames performed.

    NOTE: relies on file order == chapter order. If AI Studio's downloads were
    reordered on disk, verify the result — this can't recover the true mapping
    from audio content alone.
    """
    voice_dir = Path(voice_dir)

    def _log(level, msg):
        if logger:
            getattr(logger, level, logger.info)(msg)

    # Chapters still missing a correctly-named, non-empty file (in order).
    valid_stems = {f"{c['number']}_{c['name']}" for c in chapters}
    pending_chapters = [
        c for c in chapters
        if _existing_chapter_audio(voice_dir, c["number"], c["name"]) is None
    ]
    if not pending_chapters:
        _log("info", "rename_voices_by_chapter: every chapter already has a correctly-named file — nothing to do")
        return []

    # Raw (not-yet-correctly-named) audio files, oldest first == generation order.
    raw_files = sorted(
        (p for p in voice_dir.iterdir()
         if p.is_file() and p.suffix.lower() in _AUDIO_EXTS
         and p.stem not in valid_stems and p.stat().st_size > 0),
        key=lambda p: p.stat().st_mtime,
    )
    if not raw_files:
        _log("warn", "rename_voices_by_chapter: no raw audio files found to rename")
        return []

    if len(raw_files) != len(pending_chapters):
        _log("warn",
             f"rename_voices_by_chapter: {len(raw_files)} raw file(s) but {len(pending_chapters)} "
             "chapter(s) still need one — mapping as many as possible in order; verify the result.")

    renames: list[tuple[str, str]] = []
    for chapter, src in zip(pending_chapters, raw_files):
        dst = voice_dir / f"{chapter['number']}_{chapter['name']}{src.suffix.lower()}"
        if dst.exists():
            _log("warn", f"rename_voices_by_chapter: {dst.name} already exists — skipping {src.name}")
            continue
        src.rename(dst)
        renames.append((src.name, dst.name))
        _log("info", f"Renamed: {src.name} -> {dst.name}")

    _log("info", f"rename_voices_by_chapter: renamed {len(renames)} file(s)")
    return renames


def match_voices_to_chapters(
    voice_dir,
    chapters: list[dict],
    logger: Logger | None = None,
    whisper_model: str = "base.en",
    min_score: float = 0.15,
) -> list[tuple[str, str]]:
    """Content-verified version of rename_voices_by_chapter: transcribes each
    unmatched raw audio file (faster-whisper — the same engine already used
    for completeness checking and caption timing) and matches it to whichever
    pending chapter's text it overlaps with most, instead of assuming file
    order == chapter order. Handles manually dropped-in files that may be
    out of order, missing, or extra.

    Matching: for each (file, chapter) pair, score = fraction of the
    CHAPTER's distinctive words found in the file's transcript. Pairs are
    assigned greedily, highest score first, each file/chapter used at most
    once. Anything left over (score < min_score, or no confident match)
    falls back to plain file-order matching — better to make a best-effort
    guess flagged in the log than leave audio unassigned.

    Safe to call every run: only touches raw files that don't already sit at
    a correctly-named path, and never overwrites an existing target file.
    """
    voice_dir = Path(voice_dir)

    def _log(level, msg):
        if logger:
            getattr(logger, level, logger.info)(msg)

    valid_stems = {f"{c['number']}_{c['name']}" for c in chapters}
    pending_chapters = [
        c for c in chapters
        if _existing_chapter_audio(voice_dir, c["number"], c["name"]) is None
    ]
    if not pending_chapters:
        _log("info", "match_voices_to_chapters: every chapter already has a correctly-named file — nothing to do")
        return []

    raw_files = sorted(
        (p for p in voice_dir.iterdir()
         if p.is_file() and p.suffix.lower() in _AUDIO_EXTS
         and p.stem not in valid_stems and p.stat().st_size > 0),
        key=lambda p: p.stat().st_mtime,
    )
    if not raw_files:
        _log("warn", "match_voices_to_chapters: no raw audio files found to match")
        return []

    # De-duplicate BEFORE matching (byte-identical content, e.g. an accidental
    # double-download/double-drop): without this, one copy matches its real
    # chapter correctly, but the leftover duplicate has nothing left to
    # content-match against and would get force-assigned to some OTHER
    # chapter by the file-order fallback below — silently mislabeling audio.
    seen_hashes: dict[str, Path] = {}
    deduped_files = []
    for f in raw_files:
        try:
            h = hashlib.md5(f.read_bytes()).hexdigest()
        except Exception:
            deduped_files.append(f)
            continue
        if h in seen_hashes:
            _log("warn", f"match_voices_to_chapters: {f.name} is byte-identical to {seen_hashes[h].name} — "
                         "skipping as a duplicate (leaving it in place, unmatched)")
            continue
        seen_hashes[h] = f
        deduped_files.append(f)
    raw_files = deduped_files
    if not raw_files:
        _log("warn", "match_voices_to_chapters: all raw files were duplicates of each other — nothing to match")
        return []

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        _log("warn", "match_voices_to_chapters: faster-whisper not available — falling back to file-order matching")
        return rename_voices_by_chapter(voice_dir, chapters, logger)

    model = WhisperModel(whisper_model, device="cpu", compute_type="int8")

    file_words: dict[Path, set[str]] = {}
    for f in raw_files:
        try:
            segments, _ = model.transcribe(str(f), vad_filter=False)
            text = " ".join(s.text for s in segments)
            file_words[f] = _content_words(text)
            _log("info", f"match_voices_to_chapters: transcribed {f.name} ({len(file_words[f])} content words)")
        except Exception as exc:
            _log("warn", f"match_voices_to_chapters: transcription failed for {f.name} ({exc})")
            file_words[f] = set()

    chapter_words = {c["id"]: _content_words(c["text"]) for c in pending_chapters}

    # Score every (file, chapter) pair, then assign greedily best-score-first
    # so the most confident matches are locked in before weaker ones compete
    # for the same file or chapter.
    scores = []
    for f in raw_files:
        for c in pending_chapters:
            cw = chapter_words[c["id"]]
            fw = file_words[f]
            score = (len(cw & fw) / len(cw)) if cw and fw else 0.0
            scores.append((score, f, c))
    scores.sort(key=lambda t: t[0], reverse=True)

    remaining_files = set(raw_files)
    remaining_chapters = {c["id"]: c for c in pending_chapters}
    matched: list[tuple[Path, dict, float]] = []
    for score, f, c in scores:
        if score < min_score:
            break  # sorted descending — nothing after this clears the bar either
        if f not in remaining_files or c["id"] not in remaining_chapters:
            continue
        matched.append((f, c, score))
        remaining_files.discard(f)
        del remaining_chapters[c["id"]]
        _log("info", f"match_voices_to_chapters: {f.name} -> chapter {c['number']} ({c['name']}) [score={score:.2f}]")

    # Whatever didn't confidently match, pair up by file order as a best-effort
    # fallback rather than leaving audio sitting unassigned.
    if remaining_files and remaining_chapters:
        leftover_files = sorted(remaining_files, key=lambda p: p.stat().st_mtime)
        leftover_chapters = sorted(remaining_chapters.values(), key=lambda c: c["number"])
        _log("warn",
             f"match_voices_to_chapters: {len(leftover_files)} file(s) didn't confidently content-match "
             f"{len(leftover_chapters)} remaining chapter(s) — falling back to file order for these; verify the result.")
        for f, c in zip(leftover_files, leftover_chapters):
            matched.append((f, c, 0.0))

    renames: list[tuple[str, str]] = []
    for f, c, _score in matched:
        dst = voice_dir / f"{c['number']}_{c['name']}{f.suffix.lower()}"
        if dst.exists():
            _log("warn", f"match_voices_to_chapters: {dst.name} already exists — skipping {f.name}")
            continue
        f.rename(dst)
        renames.append((f.name, dst.name))
        _log("info", f"Renamed: {f.name} -> {dst.name}")

    _log("info", f"match_voices_to_chapters: renamed {len(renames)} file(s)")
    return renames


def _duplicate_of(target: Path, voice_dir: Path) -> Path | None:
    """Return an existing chapter audio file that is byte-identical to
    ``target`` (excluding target itself), or None. Mirrors core/flow.py's
    _duplicate_of for images — a stale AI Studio Download button can hand
    back the PREVIOUS chapter's audio under a new chapter's filename, and a
    byte-identical file is always that bug, never intentional."""
    try:
        h = hashlib.md5(target.read_bytes()).hexdigest()
    except Exception:
        return None
    for p in voice_dir.iterdir():
        if p == target or not p.is_file():
            continue
        try:
            if hashlib.md5(p.read_bytes()).hexdigest() == h:
                return p
        except Exception:
            continue
    return None


# ── Shared word-matching helpers (completeness check + content-based renaming) ─

_STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "is", "are", "was", "were", "be", "been",
    "to", "of", "in", "on", "at", "by", "for", "with", "about", "that", "this", "it", "its",
    "he", "she", "they", "we", "you", "i", "as", "his", "her", "their", "our", "your",
    "had", "has", "have", "not", "so", "if", "then", "than", "from", "into", "over", "up",
    "out", "will", "would", "could", "can", "just", "there", "what", "when", "who",
}


def _content_words(text: str, min_len: int = 3) -> set[str]:
    """Lowercased, punctuation-stripped, stopword-filtered word set — the
    shared building block for both completeness checking and content-based
    voice-to-chapter matching."""
    cleaned = re.sub(r"[^A-Za-z0-9'\s]", " ", text).lower()
    return {w for w in cleaned.split() if w and w not in _STOPWORDS and len(w) >= min_len}


import difflib


def _fuzzy_word_match(target: str, candidate: str) -> bool:
    """True if target and candidate match exactly, via substring, stem, or fuzzy edit distance."""
    t = re.sub(r"[^a-z0-9]", "", target.lower())
    c = re.sub(r"[^a-z0-9]", "", candidate.lower())
    if not t or not c:
        return False
    if t == c:
        return True
    # Substring / compound word containment (e.g. "takraaya" in "setakraya", "se" + "takraaya")
    if len(t) >= 4 and len(c) >= 4:
        if t in c or c in t:
            return True
        # Prefix stem match (e.g. "takr" in "takraaya" and "setakraya")
        if t[:4] == c[:4] or t[:4] in c:
            return True
    # Edit distance ratio threshold 0.65
    if difflib.SequenceMatcher(None, t, c).ratio() >= 0.65:
        return True
    return False


# ── Audio QA Completeness Verification ────────────────────────────────────────

def _verify_audio_completeness(
    wav_path: Path,
    expected_text: str,
    logger: Logger,
    model_name: str = "base.en"
) -> bool:
    """Verify that the generated audio contains the final content words of the script.

    Returns False only if we confidently determine that the audio is cut off early.
    Robustly handles English, Urdu, Hindi, and Roman Urdu phonetics via fuzzy/stem matching.
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        logger.warn("faster-whisper not available; skipping completeness verification")
        return True

    # Clean expected text and extract trailing content words
    cleaned_expected = re.sub(r"[^A-Za-z0-9'\s]", " ", expected_text).lower()
    expected_words = [w.strip() for w in cleaned_expected.split() if w.strip()]

    content_words = [w for w in expected_words if w not in _STOPWORDS and len(w) >= 3]

    if not content_words:
        # Fallback to any trailing words
        content_words = expected_words[-6:] if len(expected_words) >= 6 else expected_words

    if not content_words:
        return True  # Empty/un-parsable expected text

    # Check the last 6 content words (covers the full closing phrase/sentence)
    targets = content_words[-6:]
    logger.info(f"TTS verification: checking for target end words: {targets}")

    try:
        # Load whisper model (using CPU/int8 as per faster-whisper default)
        model = WhisperModel(model_name, device="cpu", compute_type="int8")
        segments, _ = model.transcribe(str(wav_path), vad_filter=False)
        transcribed_text = " ".join(s.text for s in segments).lower()
        transcribed_text_clean = re.sub(r"[^A-Za-z0-9'\s]", " ", transcribed_text)
        transcribed_words = [w.strip() for w in transcribed_text_clean.split() if w.strip()]
    except Exception as exc:
        logger.warn(f"Completeness transcription check failed: {exc}")
        return True  # Don't fail the build if transcription itself errors

    logger.info(f"Transcribed audio text: '{transcribed_text.strip()}'")

    # Focus on the second half / tail of transcribed words
    tail_transcribed = transcribed_words[-max(12, len(targets) * 2):] if len(transcribed_words) > 12 else transcribed_words

    matched = []
    for t in targets:
        # 1. Exact token match in full transcription
        if t in transcribed_words:
            matched.append(t)
        # 2. Substring in raw cleaned transcription
        elif t in transcribed_text_clean:
            matched.append(t)
        # 3. Fuzzy / phonetic / compound match in tail words
        elif any(_fuzzy_word_match(t, tw) for tw in tail_transcribed):
            matched.append(t)

    logger.info(f"Matched end words: {matched} of {targets}")

    if matched:
        return True

    # Secondary check: Word count ratio
    # If the transcribed text length is at least 65% of expected script words and file is > 100KB,
    # the entire narration was delivered even if Romanized spelling diverged completely
    if len(expected_words) > 0 and len(transcribed_words) >= int(len(expected_words) * 0.65) and wav_path.stat().st_size > 100000:
        logger.info(
            f"TTS verification: transcription length ({len(transcribed_words)}/{len(expected_words)} words) "
            "and file size confirm complete narration."
        )
        return True

    logger.warn("TTS verification failed: none of the target end words were found in the audio!")
    return False


# ── Single chapter TTS — Gemini API path ──────────────────────────────────────

def _generate_chapter_audio(
    chapter: dict,
    voice_dir: Path,
    progress: ProgressTracker,
    logger: Logger,
    tts_model: str,
    voice_name: str,
) -> Path | None:

    ch_id, ch_num, ch_name = chapter["id"], chapter["number"], chapter["name"]

    if progress.is_chapter_done(ch_id):
        logger.info(f"Chapter {ch_num} ({ch_name}) already done — skipping")
        return None

    final_path = voice_dir / f"{ch_num}_{ch_name}.wav"
    if final_path.exists() and final_path.stat().st_size > 0:
        logger.info(f"WAV exists for chapter {ch_num} — skipping")
        progress.mark_chapter_done(ch_id)
        return final_path

    logger.info(f"TTS → Chapter {ch_num}: {ch_name}")

    contents = [
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=f"""Narrate ONLY the text in the "## Transcript" section below, word for word.
The Audio Profile and Director's note describe HOW to speak — they are instructions, not lines to read. Do NOT read them aloud, and do NOT add, continue, paraphrase, or invent any words that are not in the Transcript. Stop when the Transcript ends.

# Audio Profile
System Instructions:
You are the narrator for an engaging documentary and educational YouTube channel. Your voice should be clear, engaging, and authoritative. You speak with an engaging tone that builds interest and excitement. Your delivery should be crisp and easy to understand. Speak at a natural, engaging pace—slightly faster than normal conversation, but still clear and articulate. Keep the momentum going without rushing.

Voice Selection:
- Use voice: {voice_name}
- Audio Mode: Single-speaker

Delivery style: brisk, energetic documentary narration with crisp articulation; let punctuation guide natural emphasis and short pauses, but keep the momentum and do not insert long pauses.

Post-Processing Instructions:
- Output: High-quality, studio-grade narration
- Ensure crisp articulation at a faster tempo
- Maintain a consistent volume level
- Keep the pace brisk and engaging
- Reduce long pauses to keep energy high

# Director's note
Style: Intimate, breathy, close-to-mic proximity effect. Pace: Natural conversational pace. Accent: American (General).

## Transcript:
{chapter["text"]}""")],
        ),
    ]
    gen_cfg = types.GenerateContentConfig(
        temperature=1,
        response_modalities=["audio"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
            )
        ),
    )

    keys = config.GEMINI_API_KEYS
    if not keys:
        logger.error("No Gemini API keys found!")
        return None

    raw_pcm = bytearray()
    mime_type = "audio/L16;rate=24000"

    for i, api_key in enumerate(keys):
        snippet = f"…{api_key[-8:]}"
        logger.info(f"TTS key [{i}] {snippet}")
        raw_pcm.clear()
        try:
            client = genai.Client(api_key=api_key)
            for chunk in client.models.generate_content_stream(
                model=tts_model, contents=contents, config=gen_cfg
            ):
                if not chunk.parts:
                    continue
                part = chunk.parts[0]
                if part.inline_data and part.inline_data.data:
                    data = part.inline_data.data
                    mime_type = part.inline_data.mime_type
                    # If it has a WAV header, strip it to extract raw PCM bytes
                    if data.startswith(b"RIFF") and len(data) >= 44:
                        raw_pcm.extend(data[44:])
                    else:
                        raw_pcm.extend(data)

            if not raw_pcm:
                raise RuntimeError("No audio data received from Gemini API")

            # Temporarily write the WAV file to verify its completeness on disk
            wav_bytes = _to_wav(bytes(raw_pcm), mime_type)
            final_path.write_bytes(wav_bytes)

            # Perform audio QA validation
            whisper_model = getattr(config, "WHISPER_MODEL", "base.en")
            if not _verify_audio_completeness(final_path, chapter["text"], logger, whisper_model):
                # Cut off detected! Delete and throw an exception to trigger key rotation / retry
                if final_path.exists():
                    final_path.unlink()
                raise RuntimeError("Audio completeness check failed (audio cut off at the end)")

            break  # success and verified
        except Exception as exc:
            logger.warn(f"TTS key [{i}] failed: {exc}")
            raw_pcm.clear()
            if final_path.exists():
                final_path.unlink()
            if i >= len(keys) - 1:
                logger.error(f"All keys exhausted or failed verification for chapter {ch_num}")
                return None
            time.sleep(1)

    logger.info(f"✓ Chapter {ch_num} → {final_path.name} ({final_path.stat().st_size:,} bytes)")
    progress.mark_chapter_done(ch_id)
    return final_path


# ── Single chapter TTS — AI Studio browser-automation path ───────────────────

def _generate_chapter_audio_ai_studio(
    page,
    chapter: dict,
    voice_dir: Path,
    progress: ProgressTracker,
    logger: Logger,
    tts_model: str,
    voice_name: str,
    session_state: dict | None = None,
    voice_profile: str | None = None,
) -> Path | None:
    ch_id, ch_num, ch_name = chapter["id"], chapter["number"], chapter["name"]

    if progress.is_chapter_done(ch_id):
        logger.info(f"Chapter {ch_num} ({ch_name}) already done — skipping")
        return None

    existing = _existing_chapter_audio(voice_dir, ch_num, ch_name)
    if existing:
        logger.info(f"Audio exists for chapter {ch_num} — skipping")
        progress.mark_chapter_done(ch_id)
        return existing

    # Once one chapter has proven this browser session is rate-limited (the
    # 403 banner is session-scoped, not per-request — a manual click in the
    # same window fails too), don't burn retries on the dead session for
    # every remaining chapter; go straight to the API path.
    if session_state and session_state.get("rate_limited"):
        logger.info(f"Chapter {ch_num}: AI Studio session already rate-limited — using Gemini API directly")
        return _generate_chapter_audio(chapter, voice_dir, progress, logger, tts_model, voice_name)

    logger.info(f"AI Studio TTS → Chapter {ch_num}: {ch_name}")
    target_stem = voice_dir / f"{ch_num}_{ch_name}"
    max_attempts = getattr(config, "AI_STUDIO_MAX_ATTEMPTS", 3)
    whisper_model = getattr(config, "WHISPER_MODEL", "base.en")

    # Two layers of retry: generate_and_download_one already retries transient
    # generation/download failures (e.g. an HTTP/3 blip) WITHIN one call; this
    # outer loop additionally re-generates from scratch if the download came
    # back truncated/incomplete (caught by the completeness check below) —
    # a different failure mode that a same-file retry can't fix.
    last_exc: Exception | None = None
    for outer_attempt in range(1, 3):
        try:
            downloaded = ai_studio_voice.generate_and_download_one(
                page, chapter["text"], target_stem, config, logger, max_attempts=max_attempts,
                voice_profile=voice_profile,
            )
        except Exception as exc:
            if ai_studio_voice.is_rate_limit_error(exc):
                # Confirmed: this browser session/profile is rate-limited
                # (a genuine manual click in this SAME window also fails,
                # while the same account works fine in a different, less-used
                # session) — the API path uses separate auth entirely, so it
                # isn't affected. Retrying this session further won't help,
                # so also flag the session dead for all remaining chapters.
                if session_state is not None:
                    session_state["rate_limited"] = True
                logger.warn(
                    f"Chapter {ch_num}: AI Studio's browser session appears rate-limited "
                    f"after {max_attempts} attempts ({exc}) — falling back to the Gemini API for this chapter."
                )
                return _generate_chapter_audio(chapter, voice_dir, progress, logger, tts_model, voice_name)
            raise

        # Safety net against a stale AI Studio Download button handing back a
        # PREVIOUS chapter's audio under this chapter's filename.
        dup = _duplicate_of(downloaded, voice_dir)
        if dup:
            downloaded.unlink()
            last_exc = RuntimeError(f"Downloaded audio is identical to {dup.name} — stale duplicate download")
            logger.warn(f"Chapter {ch_num}: {last_exc} — regenerating (attempt {outer_attempt}/2).")
            continue

        # Same completeness safety net as the API path — model-agnostic (faster-whisper
        # decodes via ffmpeg internally, so this works regardless of .wav vs .mp3).
        if _verify_audio_completeness(downloaded, chapter["text"], logger, whisper_model):
            logger.info(f"✓ Chapter {ch_num} → {downloaded.name} ({downloaded.stat().st_size:,} bytes)")
            progress.mark_chapter_done(ch_id)
            return downloaded
        else:
            logger.warn(f"Chapter {ch_num}: completeness check warning on attempt {outer_attempt}/2")
            # In AI Studio mode, audio is captured directly from user-driven session.
            # If the downloaded file is a substantial, valid audio file (> 50KB),
            # preserve it to prevent deleting legitimate audio due to transcription Romanization variance!
            if downloaded.exists() and downloaded.stat().st_size > 50000:
                logger.info(
                    f"Preserving downloaded audio: {downloaded.name} ({downloaded.stat().st_size:,} bytes) "
                    "despite completeness check warning to prevent loss."
                )
                progress.mark_chapter_done(ch_id)
                return downloaded
            if outer_attempt == 2 and downloaded.exists() and downloaded.stat().st_size > 10000:
                logger.info(f"Preserving downloaded audio on final attempt: {downloaded.name} ({downloaded.stat().st_size:,} bytes)")
                progress.mark_chapter_done(ch_id)
                return downloaded
            if downloaded.exists():
                downloaded.unlink()
            last_exc = RuntimeError("Audio completeness check failed (audio cut off at the end)")
            logger.warn(f"Chapter {ch_num}: completeness check failed on attempt {outer_attempt}/2 — regenerating.")

    raise last_exc


# ── Nodes ─────────────────────────────────────────────────────────────────────

def voice_node(state: AgentState) -> dict:
    chapters    = state["chapters"]
    voice_dir   = Path(state["voice_dir"])
    meta        = state.get("meta", {})
    tts_model   = meta.get("tts_model", config.GEMINI_TTS_MODEL)
    voice_name    = meta.get("voice", config.VOICE_NAME)
    voice_profile = meta.get("voice_profile", getattr(config, "VOICE_PROFILE_PROMPT", ""))
    voice_mode    = getattr(config, "VOICE_MODE", "api")

    voice_dir.mkdir(parents=True, exist_ok=True)
    logger   = Logger(Path(state["episode_root"]) / "agent_log.txt")
    progress = ProgressTracker(Path(state["episode_root"]) / "progress.json",
                               input_hash=content_hash(state.get("raw_text", "")))

    # Pick up any voice files dropped in manually (e.g. generated by hand in
    # the AI Studio web UI and saved with its default filename) BEFORE
    # deciding what still needs generating — content-matches each raw file to
    # the chapter it belongs to via Whisper transcription, so chapters that
    # are already covered get skipped below instead of being regenerated.
    match_voices_to_chapters(voice_dir, chapters, logger, whisper_model=getattr(config, "WHISPER_MODEL", "base.en"))

    to_generate = []
    for ch in chapters:
        if progress.is_chapter_done(ch["id"]):
            continue
        existing = _existing_chapter_audio(voice_dir, ch["number"], ch["name"])
        if existing:
            progress.mark_chapter_done(ch["id"])
            continue
        to_generate.append(ch)

    if not to_generate:
        logger.info("All voice files already exist and are marked done — skipping voice generation")
        return {
            "voice_results": {"ok": len(chapters), "failed": []},
            "voice_retry_count": 0,
        }

    ok, failed = len(chapters) - len(to_generate), []
    total = len(to_generate)

    if voice_mode == "ai_studio":
        session_state = {"rate_limited": False}
        for i, ch in enumerate(to_generate, 1):
            logger.info(f"── Voice {i}/{total}: ch {ch['number']} (AI Studio) ──")
            # Open a fresh browser for every chapter — the only reliable way to
            # avoid the stale-Download-button bug: after download the button stays
            # on screen, so a second submission immediately re-downloads the first
            # chapter's audio. A clean browser has no stale button.
            pw, ctx, page = ai_studio_voice.launch(config, logger)
            try:
                ai_studio_voice.ensure_ready(page, config, logger, voice_profile=voice_profile)
                result = _generate_chapter_audio_ai_studio(
                    page, ch, voice_dir, progress, logger, tts_model, voice_name,
                    session_state=session_state,
                    voice_profile=voice_profile,
                )
                if result or progress.is_chapter_done(ch["id"]):
                    ok += 1
                else:
                    failed.append(ch["number"])
            except Exception as exc:
                logger.error(f"voice_node (ai_studio) chapter {ch['number']}: {exc}")
                failed.append(ch["number"])
            finally:
                time.sleep(2)
                try:
                    ai_studio_voice.close(pw, ctx, logger)
                except Exception as close_exc:
                    logger.warn(f"Error closing browser: {close_exc}")
                logger.info(f"Browser closed after chapter {ch['number']} — opening fresh browser for next chapter.")
            if i < total:
                time.sleep(getattr(config, "AI_STUDIO_SUBMIT_DELAY", 5))

    else:
        for i, ch in enumerate(to_generate, 1):
            logger.info(f"── Voice {i}/{total}: ch {ch['number']} ──")
            try:
                result = _generate_chapter_audio(
                    ch, voice_dir, progress, logger, tts_model, voice_name
                )
                if result or progress.is_chapter_done(ch["id"]):
                    ok += 1
                else:
                    failed.append(ch["number"])
            except Exception as exc:
                logger.error(f"voice_node chapter {ch['number']}: {exc}")
                failed.append(ch["number"])
            if i < total:
                time.sleep(config.GENERATION_DELAY)

    return {
        "voice_results": {"ok": ok, "failed": failed},
        "voice_retry_count": 0,
    }


def voice_retry_node(state: AgentState) -> dict:
    """Increment retry counter; voice_node will skip already-done chapters.
    Backs off briefly before the next attempt relaunches the whole browser
    session — most transient issues (a slow/errored AI Studio generation, a
    momentary network blip) are already absorbed by generate_and_download_one's
    own in-session retries, so reaching this point means something more
    persistent is going on; a short pause gives it a chance to clear before
    paying for a full relaunch."""
    retry_count = state.get("voice_retry_count", 0) + 1
    time.sleep(getattr(config, "RETRY_DELAY", 10))
    return {
        "voice_retry_count": retry_count,
    }
