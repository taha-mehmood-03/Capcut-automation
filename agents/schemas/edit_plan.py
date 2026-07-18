"""Pydantic schemas for the CapCut Senior Editor Agent's structured output.

God-level edition: exposes every controllable feature in the CapCut draft schema
so the LLM can make frame-precise, pixel-perfect editorial decisions.
"""

from typing import Literal, Optional
from pydantic import BaseModel, Field


# ─────────────────────────────────────────────────────────────────────────────
#  Per-image controls
# ─────────────────────────────────────────────────────────────────────────────

class ImageZoomDecision(BaseModel):
    """Ken Burns zoom + camera drift decisions for one image segment."""

    image_number: int = Field(description="The PROMPT_NUMBER this decision applies to.")
    zoom_start: float = Field(
        description=(
            "Scale at segment START. LOCKED PRODUCTION RULE — exactly two motions exist: "
            "zoom IN uses zoom_start=1.0, zoom OUT uses zoom_start=1.2. No other values."
        )
    )
    zoom_end: float = Field(
        description=(
            "Scale at segment END. LOCKED PRODUCTION RULE: "
            "zoom IN uses zoom_end=1.3, zoom OUT uses zoom_end=1.0. No other values."
        )
    )
    direction: Literal["in", "out", "static"] = Field(
        description=(
            "'in' = push toward subject (1.0 → 1.3). USE FOR: close-ups, reveals, escalation. "
            "'out' = pull back (1.2 → 1.0). USE FOR: wide establishing shots, chapter endings, outro release. "
            "Do NOT use 'static' — every image must be either 'in' or 'out'."
        )
    )
    rotation_drift_deg: float = Field(
        default=0.0,
        description="ALWAYS 0.0 — no rotation drift (locked production rule)."
    )
    pan_x: float = Field(
        default=0.0,
        description="ALWAYS 0.0 — no horizontal pan (locked production rule)."
    )
    pan_y: float = Field(
        default=0.0,
        description="ALWAYS 0.0 — no vertical pan (locked production rule)."
    )
    reasoning: str = Field(
        description=(
            "One sentence explaining the creative choice for THIS specific image and script line. "
            "Reference what is happening in the narration and how the zoom/pan/rotation serves it."
        )
    )


class ColorGrade(BaseModel):
    """Per-image color grading applied via the HSL companion material."""

    image_number: int = Field(description="The PROMPT_NUMBER this grade applies to.")
    hue: int = Field(
        default=0,
        description=(
            "Hue shift in degrees (-180 to +180). "
            "0 = no shift (default). "
            "Negative = shift toward cooler/blue tones. "
            "Positive = shift toward warmer/yellow-green. "
            "Use ±10-30 for subtle color temperature adjustments."
        )
    )
    saturation: int = Field(
        default=0,
        description=(
            "Saturation adjustment (-100 to +100). "
            "0 = no change. "
            "-20 to -60 = desaturate for awe/mystery moments (deep ocean wide shots, the outro). "
            "+10 to +30 = boost for creature color pops (Dumbo octopus, bioluminescent glow). "
            "+30 to +60 = hyper-vivid for hero portrait shots."
        )
    )
    lightness: int = Field(
        default=0,
        description=(
            "Lightness/exposure adjustment (-100 to +100). "
            "0 = no change. "
            "-10 to -25 = darken for deep-sea/tension atmosphere. "
            "+5 to +15 = lift shadows for scientific detail shots. "
            "Keep most clips at 0 — use only when the image needs correction."
        )
    )
    reasoning: str = Field(
        description=(
            "One sentence: why this color grade for this specific creature/moment. "
            "Reference the emotional intent."
        )
    )


class ClipMotion(BaseModel):
    """Additional per-image motion: alpha fade-in at start of clip."""

    image_number: int = Field(description="The PROMPT_NUMBER this applies to.")
    fade_in_us: int = Field(
        default=0,
        description=(
            "Alpha fade-in duration at the START of this clip in microseconds. "
            "0 = instant cut (default). "
            "100000-300000 = very quick dip-in (0.1-0.3s), great for chapter openers. "
            "300000-600000 = gentle fade-in — use on the very first image and after slow dissolves. "
            "Only needed on images following hard cuts where you want a breather."
        )
    )
    fade_out_us: int = Field(
        default=0,
        description=(
            "Alpha fade-out duration at the END of this clip in microseconds. "
            "0 = instant cut (default). "
            "Usually handled by transitions — only set this if no transition is applied "
            "or you want a double-dip effect."
        )
    )
    reasoning: str = Field(
        description="One sentence: why the fade-in/out serves this specific image moment."
    )


# ─────────────────────────────────────────────────────────────────────────────
#  Transition controls
# ─────────────────────────────────────────────────────────────────────────────

class TransitionDecision(BaseModel):
    """Full transition control: fade duration, SFX type, and SFX volume."""

    after_image_number: int = Field(
        description="Apply this transition AFTER this image number."
    )
    fade_duration_ms: int = Field(
        description="ALWAYS 200 — every cut is a 0.2s Slow Fade cross-fade (locked production rule)."
    )
    transition_name: str = Field(
        default="Slow Fade",
        description="ALWAYS 'Slow Fade' — the plain cross-fade is the only transition used (locked production rule)."
    )
    sfx_type: Literal["whoosh_large", "whoosh_small", "impact", "silence"] = Field(
        default="whoosh_large",
        description="ALWAYS 'whoosh_large' — every cut gets exactly one swoosh, no impact/silence variants (locked production rule)."
    )
    sfx_enabled: bool = Field(
        description="ALWAYS True — every transition plays its single swoosh (locked production rule)."
    )
    sfx_volume: float = Field(
        description=(
            "0.0-1.0. 0.9-1.0 = powerful impact. 0.6-0.8 = standard. "
            "0.3-0.5 = subtle. 0.0 = off."
        )
    )
    sfx_duration_ms: int = Field(
        default=800,
        description=(
            "Duration of the SFX clip in milliseconds. "
            "600-800 = standard fast whoosh. 800-1200 = fuller impact whoosh. "
            "1200-2000 = long cinematic boom (use with 'impact' type only). "
            "Ignored when sfx_enabled=False."
        )
    )
    reasoning: str = Field(
        description="One sentence: why this fade + SFX choice for this specific cut."
    )


# ─────────────────────────────────────────────────────────────────────────────
#  Audio controls
# ─────────────────────────────────────────────────────────────────────────────

class AudioFade(BaseModel):
    """Narration audio fade-in or fade-out for one chapter WAV."""

    chapter_number: str = Field(description="Chapter number string (e.g. '01', '13').")
    fade_in_ms: int = Field(
        default=0,
        description=(
            "Narration fade-in at chapter start in milliseconds. "
            "0 = no fade. "
            "200-400 = standard soft open (use on chapter 1 and any chapter after a long dissolve). "
            "The first chapter should almost always have a 300ms fade-in."
        )
    )
    fade_out_ms: int = Field(
        default=0,
        description=(
            "Narration fade-out at chapter end in milliseconds. "
            "0 = no fade (default — transitions handle continuity). "
            "200-400 = use only on the final outro chapter for a graceful close."
        )
    )
    reasoning: str = Field(
        description="One sentence: why this fade serves this chapter's audio moment."
    )


# ─────────────────────────────────────────────────────────────────────────────
#  Text overlay controls
# ─────────────────────────────────────────────────────────────────────────────

class OverlayTextStyle(BaseModel):
    """Full typography styling for one text overlay."""

    text_color_hex: str = Field(
        default="#FFFFFF",
        description=(
            "Text fill color as hex string. "
            "#FFFFFF = white (default, universal). "
            "#FFE100 = yellow — high-energy facts, record stats (most impactful). "
            "#FF4444 = red — danger, venom, death statistics. "
            "#44CCFF = cyan-blue — scientific names, species data, depth stats. "
            "#FF8C00 = orange — temperature, heat-related facts (hydrothermal vents). "
            "Use yellow sparingly — it is the highest-impact color."
        )
    )
    stroke_color_hex: str = Field(
        default="#000000",
        description=(
            "Outline/stroke color. Always use #000000 (black) for readability over footage. "
            "Optional: #001133 for a slightly softer dark blue outline on scientific overlays."
        )
    )
    stroke_width: float = Field(
        default=0.08,
        description=(
            "Stroke thickness. 0.0 = no stroke. "
            "0.06-0.10 = standard (always use unless text is very large). "
            "0.10-0.15 = bold outline for small text on busy footage."
        )
    )
    has_shadow: bool = Field(
        default=True,
        description=(
            "Whether to add a drop shadow behind the text. "
            "True for most overlays — dramatically improves legibility over footage. "
            "False only if the pill background is already providing contrast."
        )
    )
    shadow_alpha: float = Field(
        default=0.7,
        description="Shadow opacity 0.0-1.0. 0.5-0.7 is standard."
    )
    shadow_distance: float = Field(
        default=0.04,
        description="Shadow offset distance. 0.03-0.06 is standard."
    )
    letter_spacing: float = Field(
        default=0.0,
        description="ALWAYS 0.0 — no letter spacing anywhere (locked production rule)."
    )
    bold: bool = Field(
        default=False,
        description=(
            "Apply bold. True for stat overlays and hooks. "
            "False for species names (keep elegant/italic feel)."
        )
    )
    italic: bool = Field(
        default=False,
        description="Apply italic. True for species scientific names (standard convention)."
    )
    animation_out: bool = Field(
        default=False,
        description=(
            "Add an exit animation. "
            "False most of the time — overlays usually just disappear. "
            "True for hook-style teases where the exit adds drama."
        )
    )
    animation_in_name: str = Field(
        default="Slide To Type",
        description=(
            "Entrance animation, chosen from the AVAILABLE TEXT-IN ANIMATIONS list given "
            "below. 'Slide To Type' is always available as the default. Unrecognized or "
            "omitted names fall back to the default automatically."
        )
    )
    animation_out_name: Optional[str] = Field(
        default=None,
        description=(
            "Exit animation, chosen from the AVAILABLE TEXT-OUT ANIMATIONS list given "
            "below, only used when animation_out=True. Omit if none is available yet or "
            "none fits — the builder falls back to a reasonable default automatically."
        )
    )
    animation_duration_ms: float = Field(
        default=1800,
        description=(
            "How long the entrance/exit animation itself takes to play, in milliseconds "
            "(NOT how long the text stays fully on screen — that's duration_us). "
            "PROFESSIONAL TIMING RULE: 1500-2000ms reads as intentional and polished; "
            "faster than ~800ms reads as an amateur, jarring snap. Default 1800ms."
        )
    )
    background_round_radius: float = Field(
        default=0.3,
        description=(
            "Corner radius of the pill background (0.0-1.0). "
            "0.0 = sharp rectangle. 0.3 = standard rounded pill. "
            "0.5-1.0 = very round/capsule shape. Only applies when background=True."
        )
    )


class TextOverlay(BaseModel):
    """A custom text overlay on the timeline — fully styled."""

    text: str = Field(
        description=(
            "The overlay text. Keep SHORT and punchy (under 60 chars). Clean documentary "
            "caption tone — NO emoji, NO decorative symbols, no exclamation-mark spam. "
            "Species: 'Melanocetus johnsonii'. "
            "Fact: 'Over 40 feet long'. "
            "Did you know: 'Eyes the size of dinner plates'. "
            "Stat: 'Deepest creature ever filmed'. "
            "Hook: 'What happens next will disturb you.'"
        )
    )
    style: Literal["species_name", "fact_callout", "did_you_know", "stat", "hook"] = Field(
        description=(
            "'species_name' = scientific name, italic, letter-spaced, cyan-blue. "
            "'fact_callout' = dramatic fact, yellow, bold. "
            "'did_you_know' = white, standard weight. "
            "'stat' = record number, yellow or red, bold, large font. "
            "'hook' = suspense tease, white or yellow, upper position."
        )
    )
    text_style: OverlayTextStyle = Field(
        description=(
            "Full typography styling for this overlay. "
            "Must match the semantic style: species=cyan italic, stat=yellow bold, hook=white bold."
        )
    )
    start_us: int = Field(
        description=(
            "Appearance time in microseconds. "
            "Offset 300,000-600,000µs after the image start so viewer sees the visual first."
        )
    )
    duration_us: int = Field(
        description=(
            "On-screen duration in microseconds. "
            "Species names: 2,500,000-3,000,000. Facts/Did you know: 3,000,000-4,500,000. "
            "Stats: 3,500,000-5,000,000. Hooks: 2,000,000-3,000,000."
        )
    )
    position_y: float = Field(
        description=(
            "Vertical position. 0.0 = center, negative = upper, positive = lower. "
            "-0.35 = upper (hooks). 0.30 = lower third (facts/species). 0.38 = bottom lower."
        )
    )
    position_x: float = Field(
        default=0.0,
        description=(
            "Horizontal position offset (-1.0 to +1.0 relative to frame width). "
            "0.0 = horizontally centered (default for all overlays). "
            "-0.3 = shift left. +0.3 = shift right. "
            "Use non-zero only when two overlays must coexist side-by-side "
            "(rare — usually keep at 0.0 and stagger time instead)."
        )
    )
    font_size: float = Field(
        description=(
            "Font size. Species: 7.0-8.5. Facts/Did you know: 8.5-9.5. Stats: 9.5-11.0. Hooks: 8.5-10.0."
        )
    )
    background: bool = Field(description="Semi-transparent pill background. True for almost all overlays.")
    background_alpha: float = Field(description="Pill opacity. 0.55-0.65 subtle. 0.65-0.78 strong.")
    animated: bool = Field(description="Slide-in entrance animation. True for most overlays.")
    reasoning: str = Field(
        description="One sentence: what viewer value this overlay adds at this specific narration moment."
    )


# ─────────────────────────────────────────────────────────────────────────────
#  Global / episode-level controls
# ─────────────────────────────────────────────────────────────────────────────

class CanvasStyle(BaseModel):
    """Episode-wide canvas / background settings."""

    background_color_hex: str = Field(
        default="#000000",
        description=(
            "Canvas background color shown when images don't fill the frame. "
            "#000000 = pure black (default — cinematic, professional). "
            "#0A0A1A = very dark navy — adds subtle warmth for ocean/deep-sea content. "
            "#0D0D0D = near-black with slight warmth. "
            "Only use non-black if the content has a consistent warm color palette."
        )
    )
    background_blur: float = Field(
        default=0.0,
        description=(
            "Gaussian blur on the canvas background (0.0-100.0). "
            "0.0 = sharp color (default for black). "
            "Use only if the canvas shows a blurred version of the image (letterboxing style). "
            "Not recommended for wildlife docs — keep black."
        )
    )


class CaptionStyle(BaseModel):
    """Global caption styling for the episode."""

    font_size: float = Field(
        description=(
            "Caption font size. 6.5 = default. 7.0 = bold documentary style (recommended). "
            "Never go above 7.5."
        )
    )
    animated: bool = Field(
        description="Slide-to-type entrance on captions. True is strongly recommended."
    )
    position_y: float = Field(
        description="0.35 = standard lower third. 0.38 = slightly lower, more room for overlays above."
    )
    text_color_hex: str = Field(
        default="#FFE100",
        description=(
            "Global caption text color. "
            "#FFE100 = yellow (high-energy, keeps viewer reading). "
            "#FFFFFF = white (cleaner, professional). "
            "Yellow captions are the signature look for this channel."
        )
    )
    stroke_color_hex: str = Field(
        default="#000000",
        description="Caption stroke/outline color. Always #000000 for readability."
    )
    stroke_width: float = Field(
        default=0.08,
        description="Stroke thickness. 0.08-0.11 standard for captions."
    )
    has_shadow: bool = Field(
        default=True,
        description="Drop shadow on captions. True strongly recommended for readability."
    )
    letter_spacing: float = Field(
        default=0.0,
        description="ALWAYS 0.0 — no letter spacing anywhere (locked production rule)."
    )


class EmotionalBeat(BaseModel):
    """Emotional pacing tag for one chapter."""

    chapter_number: str = Field(description="Chapter number (e.g. '01', '03').")
    beat: Literal["hook", "build", "peak", "shock", "reflection", "release", "outro"] = Field(
        description=(
            "'hook' = opening attention grab. 'build' = escalating complexity. "
            "'peak' = maximum impact. 'shock' = sudden disturbing reveal. "
            "'reflection' = quiet awe. 'release' = lighter relief. 'outro' = wrap-up."
        )
    )
    edit_note: str = Field(
        description="One sentence on how this beat feels in the edit — pacing, transition style, overlay mood."
    )


class AudioVolume(BaseModel):
    """Per-chapter narration audio volume override."""

    chapter_number: str = Field(description="Chapter number string (e.g. '01', '13').")
    volume: float = Field(
        default=1.0,
        description=(
            "Narration WAV volume multiplier for this chapter (0.0-2.0). "
            "1.0 = original level (default — use for most chapters). "
            "0.7-0.9 = slightly quieter (reflective/outro chapters). "
            "1.1-1.3 = slightly louder (hook chapter if it feels quiet). "
            "Never go above 1.5 — risks clipping."
        )
    )
    reasoning: str = Field(description="One sentence: why this volume for this chapter.")


# ─────────────────────────────────────────────────────────────────────────────
#  Clip Speed (defined before EditPlan to avoid forward-reference issues)
# ─────────────────────────────────────────────────────────────────────────────

class ClipSpeed(BaseModel):
    """Per-image playback speed override for cinematic slow-mo or fast-forward effects."""

    image_number: int = Field(description="The PROMPT_NUMBER this speed applies to.")
    speed: float = Field(
        description=(
            "Playback speed multiplier. "
            "0.25 = quarter speed (extreme slow-mo, dramatic creature strike). "
            "0.5 = half speed (slow-mo, suspenseful approach shot). "
            "0.75 = 75% slow-mo (subtle dramatic weight). "
            "1.0 = normal (use this as the default — do NOT include in output). "
            "1.5 = 150% fast (energetic montage). "
            "2.0 = double speed (time-lapse, busy environment). "
            "Never go below 0.25 or above 2.0."
        )
    )
    reasoning: str = Field(
        description=(
            "One sentence: what is happening in the narration/image that justifies "
            "a speed change. Reference the actual script text."
        )
    )


# ─────────────────────────────────────────────────────────────────────────────
#  Video/audio effects, background music, and layered compositing
#  (all resource names are looked up in templates/capcut/resource_library.json;
#  an unrecognized/omitted name always falls back gracefully — never invent a
#  name that isn't in the AVAILABLE ... list given in the prompt)
# ─────────────────────────────────────────────────────────────────────────────

class VideoEffectDecision(BaseModel):
    """A named video effect/filter/color-curve preset applied to one image
    for its full duration (no keyframing — a constant look, like HSL today)."""

    image_number: int = Field(description="The PROMPT_NUMBER this effect applies to.")
    effect_name: str = Field(
        description="Name chosen from the matching AVAILABLE list (VIDEO EFFECTS / FILTERS / COLOR CURVES)."
    )
    category: Literal["video_effects", "filters", "color_curves"] = Field(
        default="video_effects",
        description="Which library the effect_name belongs to — must match the list it was chosen from."
    )
    reasoning: str = Field(description="One sentence: why this effect serves this specific image/moment.")


class AudioEffectDecision(BaseModel):
    """A named audio effect (reverb, EQ, etc.) applied to one chapter's narration."""

    chapter_number: str = Field(description="Chapter number string (e.g. '01', '13').")
    effect_name: str = Field(description="Name chosen from the AVAILABLE AUDIO EFFECTS list.")
    reasoning: str = Field(description="One sentence: why this effect serves this chapter's audio moment.")


class BackgroundMusicDecision(BaseModel):
    """Mixing instructions for the background-music track (the file itself is
    user-supplied via config.CAPCUT_BGM_PATH — the LLM only controls the mix)."""

    volume: float = Field(
        default=0.2,
        description="BGM volume relative to narration (0.0-1.0). 0.15-0.25 is a safe, unobtrusive bed."
    )
    duck_under_narration: bool = Field(
        default=False,
        description="Reserved for future volume-ducking support. Leave False for now — has no effect yet."
    )
    reasoning: str = Field(description="One sentence: why background music suits (or doesn't suit) this episode.")


class OverlayLayerDecision(BaseModel):
    """A second, overlapping video layer composited above the base track —
    parallax depth, a picture-in-picture inset, a texture overlay, or a
    full-duration adjustment layer. See core/capcut.py::_build_overlay_track."""

    image_number: int = Field(
        description="The base-track image this overlay layer is paired with (defines its on-screen timing)."
    )
    layer_role: Literal["parallax_bg", "parallax_fg", "pip", "texture_overlay", "adjustment"] = Field(
        description=(
            "'parallax_bg'/'parallax_fg' = depth layers, each with its own zoom_start/zoom_end/pan for a "
            "3D-ish parallax feel on one striking hero image — use zoom_start/zoom_end/pan_x/pan_y. "
            "'pip' = a smaller inset (picture-in-picture) — use scale/position_x/position_y, no zoom fields. "
            "'texture_overlay' = a low-opacity texture (film grain/glass etc.) from config.CAPCUT_TEXTURE_"
            "OVERLAY_PATH composited over the image — use opacity only. "
            "'adjustment' = a full-duration grading pass over the image — pair with a VideoEffectDecision."
        )
    )
    scale: float = Field(default=1.0, description="Static size multiplier. 1.0 = frame-fill (parallax/adjustment); smaller (e.g. 0.3-0.5) for a 'pip' inset.")
    position_x: float = Field(default=0.0, description="Static horizontal offset for 'pip'/'texture_overlay'/'adjustment' (ignored for parallax, which is keyframe-driven).")
    position_y: float = Field(default=0.0, description="Static vertical offset for 'pip'/'texture_overlay'/'adjustment' (ignored for parallax, which is keyframe-driven).")
    opacity: float = Field(default=1.0, description="Constant layer opacity (0.0-1.0). Use 0.15-0.35 for texture_overlay; 1.0 for pip/parallax; 0.4-0.7 for adjustment.")
    zoom_start: Optional[float] = Field(default=None, description="Parallax only: scale at layer start — set a different rate than the base image for depth.")
    zoom_end: Optional[float] = Field(default=None, description="Parallax only: scale at layer end.")
    pan_x: float = Field(default=0.0, description="Parallax only: horizontal drift, distinct rate from the base image.")
    pan_y: float = Field(default=0.0, description="Parallax only: vertical drift, distinct rate from the base image.")
    rotation_drift_deg: float = Field(default=0.0, description="Parallax only: slow rotation drift, usually 0.")
    reasoning: str = Field(description="One sentence: why this layer serves this specific image/moment.")


# ─────────────────────────────────────────────────────────────────────────────
#  Root EditPlan
# ─────────────────────────────────────────────────────────────────────────────

class EditPlan(BaseModel):
    """Complete god-level per-episode edit plan from the Senior CapCut Editor Agent."""

    editor_brief: str = Field(
        description=(
            "3-4 sentences: your overall editorial strategy — pacing arc, emotional tone, "
            "key creative choices for transitions/overlays, and how you've matched the edit "
            "rhythm to the content type."
        )
    )
    pacing_arc: str = Field(
        description=(
            "2-3 sentences: the macro pacing shape — where energy accelerates, where it breathes, "
            "where the peak impact lands, and how the outro resolves tension."
        )
    )
    narrator_note: str = Field(
        description="One sentence: what MUST NOT change about this cut and what the key creative decision was."
    )
    emotional_beats: list[EmotionalBeat] = Field(
        description="One emotional beat per chapter — the macro creative north stars."
    )

    # ── Per-image controls ───────────────────────────────────────────────────
    image_zooms: list[ImageZoomDecision] = Field(
        description="One zoom+motion decision for EVERY image. Do NOT skip any."
    )
    color_grades: list[ColorGrade] = Field(
        description=(
            "Per-image color grading. Only include images that need non-default grading. "
            "Aim for 10-25 grades per episode. Deep-sea shots should lean desaturated/dark. "
            "Hero portrait shots should boost saturation. Outro = desaturated atmospheric."
        )
    )
    clip_motions: list[ClipMotion] = Field(
        description=(
            "Per-image alpha fade-in/out. Include for: first image, images after slow dissolves, "
            "and chapter openers for a gentle breath-in. Most images need 0,0 (no fade)."
        )
    )

    # ── Transitions ──────────────────────────────────────────────────────────
    transitions: list[TransitionDecision] = Field(
        description=(
            "One transition for every cut (N images → N-1 transitions). "
            "The rhythm of transitions IS the rhythm of the episode."
        )
    )

    # ── Audio ────────────────────────────────────────────────────────────────
    audio_fades: list[AudioFade] = Field(
        description=(
            "Narration audio fades. Always include chapter 01 with a 300ms fade-in. "
            "Include the last chapter with a 300-400ms fade-out. "
            "Other chapters: only if their start/end needs softening."
        )
    )

    # ── Text overlays ────────────────────────────────────────────────────────
    text_overlays: list[TextOverlay] = Field(
        description=(
            "6-12 overlays per episode. Scientific names, record stats, Did you know? hooks. "
            "Every overlay must have full text_style configured. "
            "Never stack two overlays simultaneously."
        )
    )

    # ── Global episode style ─────────────────────────────────────────────────
    caption_style: CaptionStyle = Field(description="Global caption typography for the episode.")
    canvas_style: CanvasStyle = Field(description="Global canvas background style.")
    audio_volumes: list[AudioVolume] = Field(
        default_factory=list,
        description=(
            "Per-chapter narration volume overrides. Only include chapters that need "
            "non-default (1.0) volume. Most chapters should be omitted (defaults to 1.0). "
            "Use sparingly — 0-3 overrides per episode maximum."
        )
    )
    clip_speeds: list[ClipSpeed] = Field(
        default_factory=list,
        description=(
            "Per-image playback speed overrides. Use sparingly for cinematic effect. "
            "0-4 speed changes per episode maximum. "
            "0.5 = half-speed (slow-mo) for dramatic reveals. "
            "1.0 = normal (omit these). "
            "1.5-2.0 = fast forward (time-lapse feel). "
            "Only use when the narration or visual explicitly calls for it."
        )
    )

    # ── Video/audio effects, background music, layered compositing ──────────
    video_effects: list[VideoEffectDecision] = Field(
        default_factory=list,
        description=(
            "Named video effects/filters/color-curve presets. Only usable if the matching "
            "AVAILABLE list below is non-empty — omit entirely if nothing has been captured yet."
        )
    )
    audio_effects: list[AudioEffectDecision] = Field(
        default_factory=list,
        description="Named audio effects per chapter. Only usable if AVAILABLE AUDIO EFFECTS is non-empty."
    )
    background_music: Optional[BackgroundMusicDecision] = Field(
        default=None,
        description=(
            "Mixing instructions for background music, if a BGM file is configured. "
            "Omit if the episode's tone doesn't call for music under narration."
        )
    )
    overlay_layers: list[OverlayLayerDecision] = Field(
        default_factory=list,
        description=(
            "Second-layer compositing: parallax depth, PIP insets, texture overlays, "
            "adjustment layers. Use sparingly — 0-3 per episode, only on the images that "
            "most benefit from it (a striking hero shot, a screen-recording-style image)."
        )
    )

