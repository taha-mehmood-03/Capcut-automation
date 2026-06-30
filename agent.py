"""
Scales and Tails - Production Agent
====================================
Drives two pipelines in sequence (or individually):
  1. Voice  - Gemini TTS (AI Studio style, streaming) -> WAV files per chapter
  2. Images - Google Flow browser automation -> PNG downloads

Run via the Streamlit UI (app.py) or directly:
  python agent.py --input <path> --mode both|voice|images [options]
"""

import argparse
import mimetypes
import os
import re
import struct
import sys
import time
from pathlib import Path

# ── Make sure project root is on the path ────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

import config
from core.logger import AgentLogger as Logger
from core.parser import parse_input_file
from core.progress import ProgressTracker

# ── Google GenAI (AI Studio TTS) ─────────────────────────────────────────────
from google import genai
from google.genai import types

# ── Playwright (Flow image automation) ───────────────────────────────────────
from core import flow
# ── CapCut draft assembly ────────────────────────────────────────────────────
from core import capcut


# ─────────────────────────────────────────────────────────────────────────────
#  TTS HELPERS  (ported directly from Google AI Studio export)
# ─────────────────────────────────────────────────────────────────────────────

def _convert_to_wav(audio_data: bytes, mime_type: str) -> bytes:
    """Build a WAV file from raw PCM bytes + the mime-type header."""
    params = _parse_audio_mime_type(mime_type)
    bits_per_sample = params["bits_per_sample"]
    sample_rate     = params["rate"]
    num_channels    = 1
    data_size       = len(audio_data)
    bytes_per_sample = bits_per_sample // 8
    block_align     = num_channels * bytes_per_sample
    byte_rate       = sample_rate * block_align
    chunk_size      = 36 + data_size          # 36 bytes before data chunk size

    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        chunk_size,
        b"WAVE",
        b"fmt ",
        16,               # Subchunk1Size (PCM)
        1,                # AudioFormat (PCM)
        num_channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_size,
    )
    return header + audio_data


def _parse_audio_mime_type(mime_type: str) -> dict:
    """Extract bits_per_sample and rate from e.g. 'audio/L16;rate=24000'."""
    bits_per_sample = 16
    rate            = 24000

    for part in mime_type.split(";"):
        part = part.strip()
        if part.lower().startswith("rate="):
            try:
                rate = int(part.split("=", 1)[1])
            except (ValueError, IndexError):
                pass
        elif part.startswith("audio/L"):
            try:
                bits_per_sample = int(part.split("L", 1)[1])
            except (ValueError, IndexError):
                pass

    return {"bits_per_sample": bits_per_sample, "rate": rate}


# =============================================================================
#  TTS  — exact AI Studio export code (zero changes to logic)
#  Only modification: file_name uses actual output path instead of placeholder,
#  and chapter text is injected into the ## Transcript section.
# =============================================================================

def save_binary_file(file_name, data):
    f = open(file_name, "wb")
    f.write(data)
    f.close()
    print(f"File saved to to: {file_name}")


def convert_to_wav(audio_data: bytes, mime_type: str) -> bytes:
    parameters = parse_audio_mime_type(mime_type)
    bits_per_sample = parameters["bits_per_sample"]
    sample_rate = parameters["rate"]
    num_channels = 1
    data_size = len(audio_data)
    bytes_per_sample = bits_per_sample // 8
    block_align = num_channels * bytes_per_sample
    byte_rate = sample_rate * block_align
    chunk_size = 36 + data_size

    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        chunk_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        num_channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_size
    )
    return header + audio_data


def parse_audio_mime_type(mime_type: str) -> dict:
    bits_per_sample = 16
    rate = 24000

    parts = mime_type.split(";")
    for param in parts:
        param = param.strip()
        if param.lower().startswith("rate="):
            try:
                rate_str = param.split("=", 1)[1]
                rate = int(rate_str)
            except (ValueError, IndexError):
                pass
        elif param.startswith("audio/L"):
            try:
                bits_per_sample = int(param.split("L", 1)[1])
            except (ValueError, IndexError):
                pass

    return {"bits_per_sample": bits_per_sample, "rate": rate}


def generate_chapter_audio(
    chapter: dict,
    voice_dir: Path,
    progress: ProgressTracker,
    tts_style_prompt: str,
    args,
    logger: Logger,
) -> Path | None:

    ch_id   = chapter["id"]
    ch_num  = chapter["number"]
    ch_name = chapter["name"]

    if progress.is_chapter_done(ch_id):
        logger.info(f"Chapter {ch_num} ({ch_name}) already done - skipping")
        return None

    final_path = voice_dir / f"{ch_num}_{ch_name}.wav"
    if final_path.exists() and final_path.stat().st_size > 0:
        logger.info(f"WAV already exists for chapter {ch_num} - skipping")
        progress.mark_chapter_done(ch_id)
        return final_path

    logger.info(f"TTS -> Chapter {ch_num}: {ch_name}")

    # ------------------------------------------------------------------
    # AI Studio configuration wrapper with Key Rotation
    # ------------------------------------------------------------------
    model = getattr(args, "tts_model", None) or config.GEMINI_TTS_MODEL
    voice_name = getattr(args, "voice", None) or config.VOICE_NAME
    contents = [
        types.Content(
            role="user",
            parts=[
                types.Part.from_text(text=f"""Narrate ONLY the text in the "## Transcript" section below, word for word.
The Audio Profile and Director's note describe HOW to speak — they are instructions, not lines to read. Do NOT read them aloud, and do NOT add, continue, paraphrase, or invent any words that are not in the Transcript. Stop when the Transcript ends.

# Audio Profile
System Instructions:
You are the narrator for "Scales and Tails," a wildlife and reptile documentary YouTube channel. Your voice should be clear, engaging, and authoritative-like a seasoned nature documentarian. You speak with a calm, curious tone that builds wonder and excitement about the natural world. Your delivery should be crisp and easy to understand. Speak at a brisk, energetic pace-slightly faster than normal conversation, but still clear and articulate. Keep the momentum going without rushing.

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
{chapter["text"]}"""),
            ],
        ),
    ]
    generate_content_config = types.GenerateContentConfig(
        temperature=1,
        response_modalities=[
            "audio",
        ],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=voice_name
                )
            )
        ),
    )

    keys_to_try = config.GEMINI_API_KEYS
    if not keys_to_try:
        logger.error("No Gemini API keys found in config.py!")
        return None

    success = False
    saved_files = []

    for i, api_key in enumerate(keys_to_try):
        key_snippet = f"...{api_key[-8:]}" if len(api_key) > 8 else api_key
        logger.info(f"Attempting TTS with API Key index {i} ({key_snippet})")

        # Clean up any leftover partial chunks from previous key attempt
        if saved_files:
            for pf in saved_files:
                if pf.exists():
                    try: pf.unlink()
                    except Exception: pass
            saved_files = []

        file_index = 0
        try:
            client = genai.Client(api_key=api_key)
            for chunk in client.models.generate_content_stream(
                model=model,
                contents=contents,
                config=generate_content_config,
            ):
                if chunk.parts is None:
                    continue
                if chunk.parts[0].inline_data and chunk.parts[0].inline_data.data:
                    file_name = str(voice_dir / f"{ch_num}_{ch_name}_part{file_index}")
                    file_index += 1
                    inline_data = chunk.parts[0].inline_data
                    data_buffer = inline_data.data
                    file_extension = mimetypes.guess_extension(inline_data.mime_type)
                    if file_extension is None:
                        file_extension = ".wav"
                        data_buffer = convert_to_wav(inline_data.data, inline_data.mime_type)
                    save_binary_file(f"{file_name}{file_extension}", data_buffer)
                    saved_files.append(Path(f"{file_name}{file_extension}"))
                else:
                    if text := chunk.text:
                        print(text)

            success = True
            break
        except Exception as exc:
            logger.warn(f"TTS stream error with API Key index {i} ({key_snippet}): {exc}")
            if i < len(keys_to_try) - 1:
                logger.warn("Rotating to the next Gemini API key in the pool...")
                time.sleep(1)
            else:
                logger.error(f"All API keys exhausted. Failed to generate TTS for chapter {ch_num}.")
                # Clean up any partial files
                for pf in saved_files:
                    if pf.exists():
                        try: pf.unlink()
                        except Exception: pass
                return None


    # ------------------------------------------------------------------
    # END OF AI STUDIO CODE
    # ------------------------------------------------------------------

    if not saved_files:
        logger.error(f"No audio data received for chapter {ch_num}")
        return None

    # Merge all part files into one final WAV
    import shutil
    if len(saved_files) == 1 and saved_files[0].suffix == ".wav":
        # Single WAV chunk — rename directly
        saved_files[0].rename(final_path)
    else:
        # Multiple chunks — stitch raw PCM into one WAV
        raw_pcm = b""
        detected_mime = "audio/L16;rate=24000"
        for part_file in saved_files:
            data = part_file.read_bytes()
            if part_file.suffix == ".wav":
                raw_pcm += data[44:]   # strip 44-byte WAV header
            else:
                raw_pcm += data
            part_file.unlink()
        final_path.write_bytes(convert_to_wav(raw_pcm, detected_mime))

    logger.success(
        f"Saved chapter {ch_num} -> {final_path.name} ({final_path.stat().st_size:,} bytes)"
    )
    progress.mark_chapter_done(ch_id)
    return final_path


# ─────────────────────────────────────────────────────────────────────────────
#  VOICE PIPELINE
# ─────────────────────────────────────────────────────────────────────────────

def run_voice_pipeline(chapters, voice_dir, progress, tts_style_prompt, args, logger):
    voice_dir.mkdir(parents=True, exist_ok=True)
    total   = len(chapters)
    success = 0
    failed  = []

    for i, chapter in enumerate(chapters, 1):
        logger.info(f"── Voice {i}/{total}: chapter {chapter['number']} ──")
        for attempt in range(1, config.MAX_RETRIES + 1):
            try:
                result = generate_chapter_audio(
                    chapter, voice_dir, progress,
                    tts_style_prompt, args, logger,
                )
                if result or progress.is_chapter_done(chapter["id"]):
                    success += 1
                    break
            except Exception as exc:
                logger.error(f"  Attempt {attempt} failed: {exc}")
                if attempt < config.MAX_RETRIES:
                    logger.info(f"  Waiting {config.RETRY_DELAY}s before retry…")
                    time.sleep(config.RETRY_DELAY)
                else:
                    failed.append(chapter["number"])

        time.sleep(config.GENERATION_DELAY)

    logger.info(f"Voice pipeline done: {success}/{total} chapters OK")
    if failed:
        logger.warn(f"Failed chapters: {failed}")
    return success, failed


# ─────────────────────────────────────────────────────────────────────────────
#  IMAGE PIPELINE  (Google Flow browser automation)
# ─────────────────────────────────────────────────────────────────────────────

def _missing_images(images, image_dir):
    """Image items whose PNG is absent or empty on disk."""
    return [
        item for item in images
        if not (flow.target_path(item, image_dir).exists()
                and flow.target_path(item, image_dir).stat().st_size > 0)
    ]


def run_image_pipeline(images, image_dir, progress, args, logger):
    if not images:
        logger.info("No image prompts found - skipping image pipeline")
        return 0, []

    image_dir.mkdir(parents=True, exist_ok=True)
    # Override config from CLI args
    config.FLOW_SUBMIT_DELAY = getattr(args, "submit_delay", config.FLOW_SUBMIT_DELAY)
    config.FLOW_DOWNLOAD_RES = getattr(args, "download_res", config.FLOW_DOWNLOAD_RES)

    pw, ctx, page = flow.launch(config, logger)
    try:
        flow.ensure_ready(page, config, logger)
        success, failed = 0, []
        total = len(images)

        for i, img_item in enumerate(images, 1):
            logger.info(f"── Image {i}/{total}: prompt {img_item['number']} ──")
            try:
                flow.generate_and_download_one(page, img_item, image_dir, progress, config, logger)
                success += 1
            except Exception as exc:
                logger.error(f"  Image {img_item['number']} failed: {exc}")
                failed.append(img_item["number"])
            time.sleep(config.FLOW_SUBMIT_DELAY)

        # ── Verify every prompt produced a saved image; regenerate any missing ──
        missing = _missing_images(images, image_dir)
        logger.info(
            f"Verifying images: {total - len(missing)}/{total} present, "
            f"{len(missing)} missing"
        )

        for item in missing:
            logger.warn(f"Missing image for prompt {item['number']} — regenerating")
            for attempt in range(1, config.MAX_RETRIES + 1):
                try:
                    flow.generate_and_download_one(
                        page, item, image_dir, progress, config, logger, force=True
                    )
                    break
                except Exception as exc:
                    logger.error(
                        f"  Regen attempt {attempt} for prompt {item['number']} failed: {exc}"
                    )
                    if attempt < config.MAX_RETRIES:
                        time.sleep(config.RETRY_DELAY)
                time.sleep(config.FLOW_SUBMIT_DELAY)

        # Final tally from what is actually on disk
        failed = [item["number"] for item in _missing_images(images, image_dir)]
        success = total - len(failed)
        logger.info(f"Image pipeline done: {success}/{total} OK")
        if failed:
            logger.warn(f"Still missing after regeneration: {failed}")
        return success, failed

    finally:
        flow.close(pw, ctx, logger)


# ─────────────────────────────────────────────────────────────────────────────
#  CAPCUT PIPELINE  (assemble a draft from images + voice)
# ─────────────────────────────────────────────────────────────────────────────

def _capcut_running():
    """True if CapCut.exe appears to be running (it autosaves over drafts)."""
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq CapCut.exe", "/NH"],
            capture_output=True, text=True, timeout=10,
        ).stdout
        return "CapCut.exe" in out
    except Exception:
        return False


def run_capcut_pipeline(episode_root, args, logger):
    if _capcut_running():
        logger.error(
            "CapCut appears to be running — close it before building the project "
            "(CapCut overwrites draft files while open). Skipping CapCut phase."
        )
        return None
    try:
        result = capcut.build_project(
            episode_root, config, logger, input_path=getattr(args, "input", None)
        )
        logger.success(f"Open CapCut to find the assembled project: {result['name']}")
        return result
    except Exception as exc:
        logger.error(f"CapCut assembly failed: {exc}")
        return None


# ─────────────────────────────────────────────────────────────────────────────
#  REPORT
# ─────────────────────────────────────────────────────────────────────────────

def write_report(root, meta, chapters, images, v_ok, v_fail, i_ok, i_fail, capcut_result=None):
    ep = meta.get("episode", "?")
    lines = [
        "=" * 60,
        f"SCALES AND TAILS - EPISODE {ep} REPORT",
        f"Video: {meta.get('video_title','')}",
        "=" * 60,
        "",
        f"Voice  : {v_ok}/{len(chapters)} chapters OK"
        + (f"  | FAILED: {v_fail}" if v_fail else ""),
        f"Images : {i_ok}/{len(images)} prompts OK"
        + (f"  | FAILED: {i_fail}" if i_fail else ""),
    ]

    if capcut_result:
        r = capcut_result
        cov = ("OK (images cover the full narration)" if r["coverage_ok"]
               else f"GAP {abs(r['audio_end_us']-r['video_end_us'])/1e6:.2f}s")
        lines += [
            f"CapCut : project '{r['name']}'  ({r['duration_us']/1e6:.1f}s)",
            f"         {r['n_images']} images | {r['n_captions']} captions | {r['n_cards']} VS cards | coverage {cov}",
        ]
        if r["flagged"]:
            lines.append(f"         eyeball these images (timing estimated): {', '.join(map(str, r['flagged']))}")

    lines += [
        "",
        "Output files:",
        f"  Voice  -> {root}/voice/",
        f"  Images -> {root}/images/",
    ]
    if capcut_result:
        lines += [
            f"  CapCut -> {capcut_result['draft_dir']}",
            "",
            f"▶ Open CapCut → the project 'ep{ep}' is ready on the timeline.",
        ]
    lines += [
        "",
        "Prerequisites for a fully automated run:",
        "  1. First image run opens Chrome — sign into Google/Flow once (it then persists).",
        "  2. Close CapCut before running (the assembly writes/overwrites the project file).",
        "",
    ]
    report = root / config.REPORT_FILE
    report.write_text("\n".join(lines), encoding="utf-8")
    return report


# ─────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="Scales & Tails production agent")
    p.add_argument("--input",        required=True, help="Path to master input .txt file")
    p.add_argument("--mode",         default="both", choices=["both", "voice", "images", "capcut"])
    p.add_argument("--voice",        default=config.VOICE_NAME)
    p.add_argument("--style",        default=config.VOICE_STYLE)
    p.add_argument("--pace",         default=config.VOICE_PACE)
    p.add_argument("--accent",       default=getattr(config, "VOICE_ACCENT", "american"))
    p.add_argument("--submit-delay", type=int, default=config.FLOW_SUBMIT_DELAY)
    p.add_argument("--download-res", default=config.FLOW_DOWNLOAD_RES)
    return p.parse_args()


def main():
    args = parse_args()

    chapters, images, meta = parse_input_file(args.input)
    # Input-file TTS settings OVERRIDE the config.py / CLI defaults when present;
    # anything not in the input falls back to the configured default.
    for _k in ("voice", "style", "pace", "accent"):
        if meta.get(_k):
            setattr(args, _k, meta[_k])
    args.tts_model = meta.get("tts_model") or config.GEMINI_TTS_MODEL
    ep   = meta.get("episode", "x")
    root = config.OUTPUT_DIR / f"ep{ep}"
    root.mkdir(parents=True, exist_ok=True)

    logger   = Logger(str(root / config.LOG_FILE))
    progress = ProgressTracker(str(root / config.PROGRESS_FILE))

    src = lambda k: "input" if meta.get(k) else "config default"
    logger.info(f"TTS config -> voice={args.voice} ({src('voice')}) | model={args.tts_model}")

    tts_style_prompt = meta.get("tts_style_prompt", config.STYLE_PROMPT)

    do_voice  = args.mode in ("both", "voice")
    do_images = args.mode in ("both", "images")
    do_capcut = args.mode in ("both", "capcut")

    # Surface the CapCut prerequisite up front so the user can act before Phase 3.
    if do_capcut and _capcut_running():
        logger.warn(
            "CapCut is currently OPEN. Close it before the run reaches the CapCut "
            "phase, or that phase will be skipped (it writes the project file)."
        )

    v_ok, v_fail, i_ok, i_fail, capcut_result = 0, [], 0, [], None

    # ── Phase 1: Voice ────────────────────────────────────────────────────────
    if do_voice:
        logger.info("==== Phase 1 · Voice (Gemini TTS streaming) ====")
        v_ok, v_fail = run_voice_pipeline(
            chapters, root / "voice", progress,
            tts_style_prompt, args, logger,
        )

    # ── Phase 2: Images ───────────────────────────────────────────────────────
    if do_images:
        logger.info("==== Phase 2 · Images (Google Flow) ====")
        i_ok, i_fail = run_image_pipeline(
            images, root / "images", progress, args, logger
        )

    # ── Phase 3: CapCut assembly ────────────────────────────────────────────────
    if do_capcut:
        logger.info("==== Phase 3 · CapCut (assemble draft from images + voice) ====")
        capcut_result = run_capcut_pipeline(root, args, logger)

    # ── Report ────────────────────────────────────────────────────────────────
    report = write_report(root, meta, chapters, images, v_ok, v_fail, i_ok, i_fail, capcut_result)
    logger.success(f"Report -> {report}")

    # ── Final summary ───────────────────────────────────────────────────────────
    parts = []
    if do_voice:  parts.append(f"voice {v_ok}/{len(chapters)}")
    if do_images: parts.append(f"images {i_ok}/{len(images)}")
    if do_capcut:
        parts.append("CapCut ready" if capcut_result else "CapCut SKIPPED (was it open?)")
    if do_capcut and capcut_result:
        logger.success(f"VIDEO READY — {' | '.join(parts)}. Open CapCut → project '{capcut_result['name']}'.")
    else:
        logger.success(f"Done — {' | '.join(parts)}.")
    logger.success("Agent finished.")


if __name__ == "__main__":
    main()
