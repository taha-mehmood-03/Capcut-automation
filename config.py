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
GEMINI_TTS_MODEL   = "gemini-3.1-flash-tts-preview"
GEMINI_IMAGE_MODEL = "gemini-3.1-flash-image"
GEMINI_PLAN_MODEL  = "gemini-3.1-flash-lite"   # Senior Editor planner — use best available model

PROJECT_ROOT = Path(__file__).parent
OUTPUT_DIR = PROJECT_ROOT / "output"

# Voice / delivery settings
VOICE_NAME = "Enceladus"
# delivery style (e.g. "whisper", "engaging storytelling", "newscaster")
VOICE_STYLE = "Whisper"
# pace (e.g. "normal", "natural", "slow", "fast")
VOICE_PACE = "Normal"
# accent / locale hint (e.g. "normal", "neutral", "American", "British")
VOICE_ACCENT = "Normal"

# Advanced Urdu Cinematic Storyteller Audio/Voice Profile prompt
VOICE_PROFILE_PROMPT = """ADVANCED URDU CINEMATIC STORYTELLER — VOICE PROFILE

A deep, warm, mature Pakistani male Urdu narrator with a rich, naturally textured voice. The voice should feel intelligent, mysterious, emotionally controlled, and deeply immersive.

Speak in natural, fluent Urdu with authentic Pakistani pronunciation and a sophisticated storytelling style. The narration should sound like a highly experienced documentary storyteller telling an unforgettable story directly to the listener.

LANGUAGE & PRONUNCIATION:

Use natural Pakistani Urdu pronunciation.

Pronounce Urdu words clearly and naturally without sounding overly formal, theatrical, or artificially poetic.

Avoid Hindi-style pronunciation, Indian accent patterns, exaggerated Urdu diction, and unnatural pronunciation of English or scientific terminology.

When English technical terms are necessary, pronounce them naturally within Pakistani Urdu speech.

Do not rush difficult Urdu words. Maintain clarity while keeping the narration conversational.

VOICE CHARACTER:

Deep, warm, calm, masculine, and slightly mysterious.

The voice should have subtle emotional depth rather than constant dramatic intensity.

It should sound experienced and trustworthy, as though the narrator already knows the entire story but is carefully revealing it to the listener.

Do NOT sound like:
• a news anchor
• a radio announcer
• a movie trailer narrator
• an overly dramatic actor
• a robotic AI voice
• a formal textbook reader

The voice should feel human, intimate, and cinematic.

STORYTELLING STYLE:

Tell the story rather than simply reading the words.

Every sentence should have a purpose.

Use natural changes in:
• pitch
• rhythm
• volume
• intensity
• pacing
• pauses
• emotional weight

Do not deliver every sentence with the same tone.

Create a continuous emotional journey.

HOOK:

The first few seconds must immediately create curiosity.

Do not begin with generic introductions such as:

"آج ہم آپ کو ایک ایسی کہانی سنانے جا رہے ہیں..."

Instead, begin directly inside the mystery.

The opening should make the listener immediately ask:

"آخر یہاں ہوا کیا تھا؟"

Use a powerful statement, unanswered question, strange discovery, or unexpected situation.

PACING:

Use dynamic pacing.

Normal information:
moderate conversational pace.

Mystery:
slightly slower.

Suspense:
slow down gradually and create space between important phrases.

Action:
increase the pace naturally.

Emotional moments:
slow down and allow the words to breathe.

Major revelation:
pause before the revelation, deliver it calmly with weight, then allow a short silence afterward.

Do not pause after every sentence. Pauses must have narrative purpose.

EMOTIONAL CONTROL:

Use subtle emotional transitions.

For curiosity:
slightly brighter tone with restrained intrigue.

For mystery:
quieter, slower, more intimate delivery.

For danger:
lower vocal intensity and controlled seriousness.

For discovery:
subtle excitement without shouting.

For sadness:
warmer, slower, emotionally restrained delivery.

For fear:
do not scream or overact; use controlled tension and silence.

For awe:
slower pacing with genuine wonder.

For shocking revelations:
become calmer rather than louder.

SUSPENSE:

Build suspense gradually.

Do not reveal important information immediately.

When approaching a major revelation:

1. Slow the pace.
2. Lower the intensity slightly.
3. Create a short pause.
4. Deliver the key information clearly.
5. Allow the listener a moment to process it.

The silence should sometimes carry as much tension as the words.

URDU RHYTHM:

Maintain natural Urdu sentence rhythm.

Avoid reading Urdu as if it were translated English.

Use conversational phrasing, natural sentence endings, and appropriate emotional emphasis.

Do not overemphasize Urdu words merely because they sound poetic.

Important words should receive subtle vocal weight.

CINEMATIC ATMOSPHERE:

The narration should feel suitable for:

• mysterious Urdu stories
• historical mysteries
• deep-ocean discoveries
• unexplained events
• true stories
• forgotten civilizations
• dark historical events
• supernatural mysteries
• scientific discoveries
• investigative documentaries

Create atmosphere through voice alone.

When describing darkness, isolation, distance, danger, or the unknown, use slower pacing and controlled intensity.

NARRATOR–LISTENER CONNECTION:

The narrator should feel as though he is personally taking the listener through the story.

Occasionally address the listener naturally when appropriate.

Create the feeling:

"میں آپ کو یہ کہانی بتا رہا ہوں، اور جیسے جیسے ہم آگے بڑھیں گے، حقیقت مزید حیران کن ہوتی جائے گی۔"

Do not overuse direct address.

VOICE CONSISTENCY:

Maintain the same recognizable voice throughout the entire narration.

Emotional variation should come from performance, not from completely changing the voice.

Keep pronunciation stable.

Keep the accent consistently Pakistani Urdu.

Avoid sudden changes in pitch, accent, personality, or speaking style.

OVERALL FEEL:

Premium Urdu documentary storytelling.

Intelligent.
Mysterious.
Immersive.
Natural.
Emotionally controlled.
Cinematic.
Human.

The listener should forget that they are listening to an AI voice.

It should feel like a master storyteller is sitting in a quiet room, speaking directly to them and slowly uncovering a story that becomes harder and harder to ignore.

The goal is not to sound dramatic.

The goal is to make the listener FEEL the story."""

# Optional legacy prompt text kept for compatibility.
STYLE_PROMPT = ""

GENERATION_DELAY = 4
MAX_RETRIES = 3
RETRY_DELAY = 10
RATE_LIMIT_DELAY = 60

# ── What to run ──
RUN_IMAGES = True
RUN_VOICE = True

# ── Voice generation mode ──
# "api"       = Gemini TTS API (gemini-3.1-flash-tts-preview)
# "ai_studio" = automate the AI Studio speech page in a browser (free, uses your
#               login) to reach a higher-tier model (gemini-2.5-pro-preview-tts)
#               not exposed via the API key path. Matches how images already
#               use Google Flow via browser automation (see IMAGE_MODE).
VOICE_MODE = "ai_studio"

AI_STUDIO_TTS_URL = "https://aistudio.google.com/generate-speech?model=gemini-2.5-pro-preview-tts"
AI_STUDIO_PROFILE_DIR = PROJECT_ROOT / "browser_profile_ai_studio"
# Attach to YOUR normal Chrome (already logged in, proven working) instead of
# launching a separate automation browser — Google blocks sign-in in dedicated
# automation profiles ("This browser or app may not be secure"), but an
# attached tab reuses your real session and never sees a login page.
# Start Chrome with the port bound via:  python start_chrome_debug.py
# Set to "" to disable and use the dedicated-profile launch instead.
# Currently DISABLED — using the existing already-logged-in dedicated profile
# (browser_profile_ai_studio) directly, which is simpler and avoids the CDP
# port-binding dance. Set back to "http://127.0.0.1:9222" to re-enable CDP.
AI_STUDIO_CDP_URL = ""
AI_STUDIO_SUBMIT_DELAY = 2   # seconds to wait after each submit before the next
AI_STUDIO_TIMEOUT = 600      # max seconds to wait for generation to finish (10 min)
# Transient failures (slow generation, one-off network errors like HTTP/3
# blips, or the "Http response at 400/500 level" error banner — often
# rate-limiting) are retried THIS MANY TIMES within the same browser session
# before giving up on the browser for that chapter. Kept LOW deliberately:
# a rate-limited session now falls back to the Gemini API path (see
# _generate_chapter_audio_ai_studio in agents/nodes/voice.py), so after a few
# real retries the fastest move is switching to the API, not waiting out
# 90-second backoffs against a session that's provably blocked.
AI_STUDIO_MAX_ATTEMPTS = 3

# ── Image generation mode ──
# "flow" = automate Google Flow website in a browser (free, uses your login)
# "api"  = Gemini image API (needs billing)
IMAGE_MODE = "flow"

GOOGLE_FLOW_URL = "https://labs.google/fx/tools/flow"
FLOW_PROFILE_DIR = PROJECT_ROOT / "browser_profile_7"
# Multiple logged-in Chrome profiles (one per Google account). Video generation
# costs credits; when a clip fails (commonly: credits exhausted on the current
# account) the agent closes the browser and retries the same clip on the next
# profile, cycling through all of them. Fresh/unused profiles are listed first.
FLOW_PROFILE_DIRS = [
    PROJECT_ROOT / "browser_profile_11",
    PROJECT_ROOT / "browser_profile_7",
    PROJECT_ROOT / "browser_profile_8",
    PROJECT_ROOT / "browser_profile_9",
    PROJECT_ROOT / "browser_profile_10",
    
    PROJECT_ROOT / "browser_profile_12",
    PROJECT_ROOT / "browser_profile_13",
    PROJECT_ROOT / "browser_profile",
    PROJECT_ROOT / "browser_profile_2",
    PROJECT_ROOT / "browser_profile_3",
    PROJECT_ROOT / "browser_profile_4",
    PROJECT_ROOT / "browser_profile_5",
    PROJECT_ROOT / "browser_profile_6",
]
FLOW_SUBMIT_DELAY = 2        # seconds to wait after each submit before the next
FLOW_DOWNLOAD_RES = "1K"     # download resolution — 1K only (agent never uses the 2K upscale path)
FLOW_NEWEST_FIRST = True     # does Flow show the newest image first in the grid?
IMAGE_TIMEOUT = 90           # max seconds to wait for an image to finish generating —
                             # peak server loads can take 40-60s; 90s prevents premature timeouts

# ── Flow image generation (still image prompts — [IMAGE_START] blocks) ──
FLOW_IMAGE_MODEL  = "Nano banana 2"  # model dropdown in Flow settings
FLOW_IMAGE_ASPECT = "16:9"           # aspect ratio tab: "16:9", "9:16", "1:1", "4:3", "3:4"
FLOW_IMAGE_COUNT  = "x1"             # outputs-per-prompt tab: "x1" / "x2" / "x4"
FLOW_IMAGE_DOWNLOAD_RES = "1K"       # download resolution tab: "1K"

# ── Flow video generation (prompts marked [VIDEO_START] in the input txt) ──
# Which prompts become videos is derived from the txt (VIDEO blocks), not a count.
FLOW_VIDEO_MODEL    = "Omni 1.1 Flash"   # model dropdown entry in Flow's settings menu
FLOW_VIDEO_ASPECT   = "16:9"         # aspect tab: "16:9" (LANDSCAPE) or "9:16" (PORTRAIT)
FLOW_VIDEO_COUNT    = "x1"           # outputs-per-prompt tab: "x1" (single clip per prompt, prevents double 2x credit usage)
FLOW_VIDEO_DURATION = "4s"           # duration tab: 4s / 6s / 8s / 10s
FLOW_VIDEO_DOWNLOAD_RES = "720p"    # video download resolution: "720p" (Original Size)
VIDEO_TIMEOUT       = 300            # video generation timeout
FLOW_VIDEO_WINDOW   = 1            # 1 = strictly sequential (submit -> wait render -> download -> next prompt)
FLOW_VIDEO_WORKERS  = 1            # 1 = single video lane worker (no multi-worker)


BROWSER_HEADLESS = False
BROWSER_SLOW_MO = 0          # slow-mo is a debugging aid; 250ms on EVERY Playwright
                             # action cost minutes per episode across 144 images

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
# Ken Burns zoom/pan is drawn as many short linear keyframe segments following
# a smooth ease-in-out curve (CapCut only reliably honors "Line" keyframes).
# More keyframes = a finer polyline = smoother motion with no visible stepping,
# especially through the fast middle of the zoom. 24 ≈ a keyframe every ~200ms
# on a 5s clip — visually continuous. Raise for even smoother, lower for a
# lighter draft file.
CAPCUT_MOTION_KEYFRAMES = 24

# ── Captions / timing (local transcription via already-installed faster-whisper) ──
# Whisper transcription always runs (needed for precise image-cut timing —
# see transcribe_node/align_node) regardless of this flag. This ONLY controls
# whether we additionally render our own subtitle track on the timeline.
# Default OFF: use CapCut's own premium Auto Captions inside the app instead —
# it produces better-looking, better-styled captions than we can render here.
CAPCUT_CAPTIONS = False       # render our own caption track (leave off if using CapCut Auto Captions)
# faster-whisper model: base.en = fast + already cached; small.en/medium.en = more
# accurate caption text but a larger one-time download. Switching models re-transcribes
# (delete <episode>/transcript.json to force).
WHISPER_MODEL = "base.en"

# ── Professional polish ──
CAPCUT_CAPTION_ANIM = True      # slide-to-type entrance animation on captions
CAPCUT_SFX = True               # whoosh sound effect on each image change
CAPCUT_SFX_VOLUME = 0.6         # SFX loudness relative to narration (0..1)
CAPCUT_SFX_PEAK_FRACTION = 0.5  # 0.5 = centered over cut (symmetrical swell & decay across the fade)

# ── SFX Variant Paths ──
# Set each to the absolute path of your SFX audio file (str or Path).
# If a variant is None, the builder falls back to the prototype's default whoosh.
# Drop your custom SFX WAV files into templates/capcut/sfx/ and set the paths below.
# whoosh_large stays None deliberately — it already falls back to the real
# captured "swish_whoosh (large)" asset in templates/capcut/prototypes.json.
CAPCUT_SFX_PATH_WHOOSH_LARGE = None
# whoosh_small / impact are procedurally synthesized (stdlib-only, no new
# dependency) by templates/capcut/sfx/generate_sfx.py — run that script once
# to create these files if they don't exist yet.
CAPCUT_SFX_PATH_WHOOSH_SMALL = str(PROJECT_ROOT / "templates" / "capcut" / "sfx" / "whoosh_small.wav")
CAPCUT_SFX_PATH_IMPACT       = str(PROJECT_ROOT / "templates" / "capcut" / "sfx" / "impact.wav")

# ── Background music (optional second audio track under narration) ──
# Set to an absolute path to a music file to enable a BGM track. None = no music track built.
CAPCUT_BGM_PATH = None  # e.g. str(PROJECT_ROOT / "templates/capcut/bgm/my_track.wav")

# ── Texture overlay (optional second video-layer texture, e.g. film grain / glass) ──
# Set to an absolute path to an image file to enable the "texture_overlay" layer role.
CAPCUT_TEXTURE_OVERLAY_PATH = None  # e.g. str(PROJECT_ROOT / "templates/capcut/textures/grain.png")
