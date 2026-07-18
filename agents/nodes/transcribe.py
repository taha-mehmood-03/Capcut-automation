"""transcribe_node — runs faster-whisper on all chapter WAVs and produces
word-level timestamps and caption chunks.

Caches result to transcript.json so re-runs skip whisper entirely.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import config
from agents.state import AgentState
from core.logger import AgentLogger as Logger
from core import transcribe


def transcribe_node(state: AgentState) -> dict:
    episode_root = Path(state["episode_root"])
    voice_dir    = Path(state["voice_dir"])
    logger       = Logger(episode_root / "agent_log.txt")

    # Collect sorted WAV paths
    wav_paths = sorted(voice_dir.glob("*.wav"), key=lambda p: p.name)
    if not wav_paths:
        logger.error("transcribe_node: no WAV files found in voice_dir")
        return {
            "wav_paths":       [],
            "wav_durations":   [],
            "word_timestamps": [],
            "caption_chunks":  [],
            "current_phase":   "transcribe",
            "errors": state.get("errors", []) + ["transcribe_node: no WAV files found"],
        }

    cache_path = episode_root / "transcript.json"

    # Fingerprint of the exact WAV set the transcript describes. If any file
    # is added, removed, replaced, or manually pasted over (same name, new
    # audio), the signature changes and the cache is invalid — aligning
    # images against a transcript of DIFFERENT audio is exactly the
    # misalignment bug this guards against.
    wav_signature = [
        [p.name, p.stat().st_size, p.stat().st_mtime_ns] for p in wav_paths
    ]

    # Load from cache only if it was built from these exact WAVs
    if cache_path.exists():
        try:
            with cache_path.open(encoding="utf-8") as f:
                cached = json.load(f)
            if cached.get("wav_signature") == wav_signature:
                logger.info("transcribe_node: loading cached transcript.json")
                return {
                    "wav_paths":       [str(p) for p in wav_paths],
                    "wav_durations":   cached["wav_durations"],
                    "word_timestamps": cached["word_timestamps"],
                    "caption_chunks":  cached["caption_chunks"],
                    "current_phase":   "transcribe",
                }
            # Legacy caches (no signature) are also treated as stale — they
            # may describe long-gone audio.
            logger.warn(
                "transcribe_node: cached transcript.json does not match the "
                "current voice WAVs — re-transcribing with Whisper."
            )
        except Exception as exc:
            logger.warn(f"transcribe_node: cache load failed ({exc}), re-transcribing")

    logger.info(f"transcribe_node: transcribing {len(wav_paths)} WAVs with Whisper")

    # Run transcription
    words, captions = transcribe.get_transcript(
        episode_root=episode_root,
        wav_paths=wav_paths,
        model_name=config.WHISPER_MODEL,
        logger=logger,
    )
    wav_durations = [transcribe._wav_dur_us(p) for p in wav_paths]

    # Serialize for cache (tuples → lists for JSON)
    word_list = [(w, int(s), int(e)) for w, s, e in words]

    cache_data = {
        "wav_signature":   wav_signature,
        "wav_durations":   wav_durations,
        "word_timestamps": word_list,
        "caption_chunks":  captions,
    }
    try:
        # Atomic write: a crash mid-dump would otherwise leave a truncated
        # transcript.json that exists() but fails to json.load() — poisoning
        # every future run's cache-check instead of just re-transcribing.
        tmp_path = cache_path.with_suffix(".json.tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(cache_data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, cache_path)
        logger.info(f"transcribe_node: cached → {cache_path.name}")
    except Exception as exc:
        logger.warn(f"transcribe_node: cache write failed: {exc}")

    return {
        "wav_paths":       [str(p) for p in wav_paths],
        "wav_durations":   wav_durations,
        "word_timestamps": word_list,
        "caption_chunks":  captions,
        "current_phase":   "transcribe",
    }
