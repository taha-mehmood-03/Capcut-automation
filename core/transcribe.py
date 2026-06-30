
"""Local transcription of narration WAVs into timed words + caption chunks.

Uses faster-whisper (already installed — no new dependency). The result feeds two
things in the CapCut builder:
  * word-level timing to anchor each image to its spoken line, and
  * caption phrase chunks to lay subtitles on the timeline.

Times returned are absolute microseconds across the whole narration (chapters
placed back-to-back, matching how the audio track is built). Results are cached to
``<episode>/transcript.json`` so re-builds don't re-transcribe.
"""

import json
import wave
from pathlib import Path


_model_cache = {}


def _get_model(name):
    from faster_whisper import WhisperModel  # imported lazily; optional feature
    if name not in _model_cache:
        _model_cache[name] = WhisperModel(name, device="cpu", compute_type="int8")
    return _model_cache[name]


def _wav_dur_us(p):
    with wave.open(str(p), "rb") as w:
        return int(round(w.getnframes() / (w.getframerate() or 1) * 1_000_000))


def transcribe_words(wav_paths, model_name="small.en", logger=None):
    """Transcribe chapter WAVs (in order) -> [(word, start_us, end_us), ...] absolute."""
    model = _get_model(model_name)
    words = []
    offset = 0
    for p in wav_paths:
        dur = _wav_dur_us(p)
        segs, _info = model.transcribe(str(p), word_timestamps=True, vad_filter=False)
        for s in segs:
            for w in (s.words or []):
                txt = w.word.strip()
                if not txt:
                    continue
                words.append((txt, offset + int(w.start * 1_000_000),
                              offset + int(w.end * 1_000_000)))
        if logger:
            logger.info(f"  transcribed {p.name} ({dur/1e6:.1f}s)")
        offset += dur
    return words


def chunk_captions(words, max_words=7, max_gap_us=600_000):
    """Group words into short on-screen captions.

    Breaks on sentence punctuation, a long silent gap, or a word cap. Each caption
    carries word-level relative timing (ms) for CapCut's per-word highlight.
    """
    groups, cur = [], []
    for w in words:
        if cur:
            gap = w[1] - cur[-1][2]
            ends_sentence = cur[-1][0][-1:] in ".?!"
            if len(cur) >= max_words or ends_sentence or gap > max_gap_us:
                groups.append(cur)
                cur = []
        cur.append(w)
    if cur:
        groups.append(cur)

    caps = []
    for g in groups:
        toks = [x[0] for x in g]
        text = " ".join(toks)
        start, end = g[0][1], g[-1][2]
        wl = {"text": [], "start_time": [], "end_time": []}
        for x in g:
            wl["text"].append(x[0])
            wl["start_time"].append(max(0, int((x[1] - start) / 1000)))
            wl["end_time"].append(max(0, int((x[2] - start) / 1000)))
        caps.append({"text": text, "start_us": start, "end_us": end, "words": wl})
    return caps


def _audio_sig(wav_paths):
    """Fingerprint of the audio set; changes if any WAV is regenerated/resized."""
    return [[p.name, p.stat().st_size] for p in wav_paths]


def get_transcript(episode_root, wav_paths, model_name="small.en", logger=None, force=False):
    """Return (words, captions), using a cached transcript.json when available and
    still valid (same model AND same audio fingerprint — so regenerated voice forces
    a re-transcribe)."""
    cache = Path(episode_root) / "transcript.json"
    sig = _audio_sig(wav_paths)
    if cache.exists() and not force:
        try:
            d = json.loads(cache.read_text(encoding="utf-8"))
            if d.get("model") == model_name and d.get("sig") == sig and d.get("words"):
                if logger:
                    logger.info(f"Using cached transcript ({len(d['words'])} words)")
                words = [tuple(w) for w in d["words"]]
                return words, d.get("captions") or chunk_captions(words)
            if logger and d.get("words"):
                logger.info("Audio changed since last transcript — re-transcribing")
        except Exception:
            pass
    if logger:
        logger.info(f"Transcribing {len(wav_paths)} chapters with faster-whisper '{model_name}'...")
    words = transcribe_words(wav_paths, model_name, logger)
    captions = chunk_captions(words)
    try:
        cache.write_text(json.dumps(
            {"model": model_name, "sig": sig, "words": words, "captions": captions},
            ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return words, captions
