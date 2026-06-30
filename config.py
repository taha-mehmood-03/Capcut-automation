import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# API keys are read from environment / .env only (never hardcoded — .env is gitignored).
GEMINI_API_KEYS = [
    os.getenv("GEMINI_API_KEY", "").strip(),
    os.getenv("GEMINI_API_KEY_2", "").strip(),
    os.getenv("GEMINI_API_KEY_3", "").strip(),
    os.getenv("GEMINI_API_KEY_4", "").strip(),
]
GEMINI_API_KEYS = [k for k in GEMINI_API_KEYS if k]
GEMINI_API_KEY = GEMINI_API_KEYS[0] if GEMINI_API_KEYS else ""
GEMINI_TTS_MODEL = "gemini-3.1-flash-tts-preview"
GEMINI_IMAGE_MODEL = "gemini-3.1-flash-image"

PROJECT_ROOT = Path(__file__).parent
OUTPUT_DIR = PROJECT_ROOT / "output"

# Voice / delivery settings
VOICE_NAME = "Enceladus"
# delivery style (e.g. "whisper", "engaging storytelling", "newscaster")
VOICE_STYLE = "whisper"
# pace (e.g. "natural", "slow", "fast")
VOICE_PACE = "natural"
# accent / locale hint (e.g. "american", "british")
VOICE_ACCENT = "american"

# Optional legacy prompt text kept for compatibility. The TTS flow now sends
# the chapter text directly and relies on the Gemini model's configured voice
# and instructions in AI Studio.
STYLE_PROMPT = ""

GENERATION_DELAY = 4
MAX_RETRIES = 3
RETRY_DELAY = 10
RATE_LIMIT_DELAY = 60

# ── What to run ──
RUN_IMAGES = True
RUN_VOICE = True

# ── Image generation mode ──
# "flow" = automate Google Flow website in a browser (free, uses your login)
# "api"  = Gemini image API (needs billing)
IMAGE_MODE = "flow"

GOOGLE_FLOW_URL = "https://labs.google/fx/tools/flow"
FLOW_PROFILE_DIR = PROJECT_ROOT / "browser_profile"
FLOW_SUBMIT_DELAY = 5        # seconds to wait after each submit before the next
FLOW_DOWNLOAD_RES = "1K"     # resolution to download (1K / 2K)
FLOW_NEWEST_FIRST = True     # does Flow show the newest image first in the grid?
IMAGE_TIMEOUT = 180          # max seconds to wait for an image to finish generating
BROWSER_HEADLESS = False
BROWSER_SLOW_MO = 250

REPORT_FILE = "report.txt"
PROGRESS_FILE = "progress.json"
LOG_FILE = "agent_log.txt"

# ── CapCut assembly (Phase 3) ──
# Where CapCut keeps its local drafts (the generated project is dropped here so
# it shows up in CapCut's project list on launch).
CAPCUT_DRAFT_DIR = Path(
    os.path.expandvars(r"%LOCALAPPDATA%\CapCut\User Data\Projects\com.lveditor.draft")
)
CANVAS_W = 1920              # horizontal 16:9
CANVAS_H = 1080
CAPCUT_FADE_US = 400_000     # fast fade transition between images (microseconds)
CAPCUT_ZOOM_START = 1.0      # Ken Burns: 100% ...
CAPCUT_ZOOM_END = 1.3        # ... -> 130% across each image

# ── Captions / timing (local transcription via already-installed faster-whisper) ──
CAPCUT_CAPTIONS = True       # generate a caption track + anchor image timing to speech
# faster-whisper model: base.en = fast + already cached; small.en/medium.en = more
# accurate caption text but a larger one-time download. Switching models re-transcribes
# (delete <episode>/transcript.json to force).
WHISPER_MODEL = "base.en"

# ── Section heading cards (shown at the start of each content chapter) ──
CAPCUT_SECTION_HEADINGS = True  # "A VS B" for vs-chapters, else the section title; intro/outro skipped
CAPCUT_HEADING_US = 2_800_000   # how long each card stays on screen
CAPCUT_HEADING_FONT = 12.0      # heading font size (captions are 6.5); centered
CAPCUT_HEADING_CARD_BG = True   # semi-transparent rounded background behind heading text
CAPCUT_TITLE_CARD = True        # a main title card (VIDEO_TITLE) over the first image

# ── Professional polish ──
CAPCUT_CAPTION_ANIM = True      # slide-to-type entrance animation on captions
CAPCUT_SFX = True               # whoosh sound effect on each image change
CAPCUT_SFX_VOLUME = 0.6         # SFX loudness relative to narration (0..1)
