"""Quick test: generate TTS for Chapter 1 only and save to output/ep3/voice/"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

import config
from core.logger import AgentLogger as Logger
from core.parser import parse_input_file
from core.progress import ProgressTracker

# Import TTS functions from voice node
from agents.nodes.voice import _generate_chapter_audio as generate_chapter_audio


class _Args:
    voice  = config.VOICE_NAME   # Enceladus
    style  = config.VOICE_STYLE
    pace   = config.VOICE_PACE
    accent = getattr(config, "VOICE_ACCENT", "american")


def main():
    input_path = Path("templates/_uploaded_input.txt")
    chapters, _, meta = parse_input_file(str(input_path))

    ep   = meta.get("episode", "x")
    root = config.OUTPUT_DIR / f"ep{ep}"
    root.mkdir(parents=True, exist_ok=True)

    voice_dir = root / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)

    logger   = Logger(str(root / config.LOG_FILE))
    progress = ProgressTracker(str(root / config.PROGRESS_FILE))
    tts_style_prompt = meta.get("tts_style_prompt", config.STYLE_PROMPT)

    # Only chapter 1 — force re-generate even if already marked done
    ch1 = chapters[0]
    progress.data["completed_chapters"] = [
        c for c in progress.data["completed_chapters"] if c != ch1["id"]
    ]
    progress.save()
    logger.info(f"Testing TTS on Chapter {ch1['number']}: {ch1['name']}")
    logger.info(f"Voice: {_Args.voice}  Model: {config.GEMINI_TTS_MODEL}")
    logger.info(f"Text preview: {ch1['text'][:120]}...")

    tts_model   = meta.get("tts_model", config.GEMINI_TTS_MODEL)
    voice_name  = meta.get("voice", config.VOICE_NAME)

    result = generate_chapter_audio(
        ch1, voice_dir, progress, logger, tts_model, voice_name
    )

    if result:
        logger.success(f"[DONE] Chapter 1 audio saved: {result}")
    else:
        logger.error("[FAIL] No audio generated for Chapter 1")


if __name__ == "__main__":
    main()
