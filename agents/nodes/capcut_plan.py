"""capcut_plan_node — the Senior CapCut Editor Agent.

v2: Dynamic genre detection (deep_sea · reptiles_venomous · savanna_safari ·
space_cosmic · history · science_tech · arctic_polar · jungle_rainforest ·
emotional_fiction · general) adapts all colour-grading, transition-rhythm,
SFX, overlay palette, and canvas rules to the specific topic of each video.


Temp    : 0.9 — creative but schema-safe
Timing  : READ-ONLY — image_timings written by align_node are SACRED.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from langchain_google_genai import ChatGoogleGenerativeAI

import config
from agents.schemas.edit_plan import EditPlan
from agents.state import AgentState
from core.logger import AgentLogger as Logger
from core.plan_validation import auto_fix_audio_fades, auto_fix_overlay_overlaps, enforce_style_rules, format_violations_for_prompt, validate_edit_plan
from core.resource_library import available_names


# ─────────────────────────────────────────────────────────────────────────────
#  Genre detection
# ─────────────────────────────────────────────────────────────────────────────

_GENRE_KW: dict[str, list[str]] = {
    "deep_sea": [
        "deep sea","deep-sea","ocean","abyss","abyssal","underwater","marine",
        "squid","anglerfish","bioluminescent","mariana","trench","hydrothermal",
        "isopod","barreleye","goblin shark","frilled shark","vampire squid",
        "dumbo octopus","yeti crab","giant squid","eel","submarine",
    ],
    "reptiles_venomous": [
        "snake","venom","venomous","reptile","cobra","mamba","viper","taipan",
        "rattlesnake","python","lizard","deadly","dangerous","toxic","poison",
        "bite","fangs","scales and tails","herpetology","king cobra",
    ],
    "savanna_safari": [
        "lion","elephant","cheetah","leopard","giraffe","zebra","safari",
        "savanna","africa","serengeti","wildebeest","hippo","rhino","hunt",
    ],
    "space_cosmic": [
        "space","galaxy","universe","planet","star","cosmos","nasa","astronaut",
        "black hole","nebula","asteroid","supernova","milky way","solar system",
        "mars","moon","cosmic","orbital","telescope",
    ],
    "history": [
        "history","ancient","war","empire","century","historical","civilization",
        "roman","greek","medieval","pharaoh","egypt","wwii","world war",
        "battle","revolution","dynasty",
    ],
    "science_tech": [
        "science","technology","ai","robot","quantum","physics","chemistry",
        "biology","laboratory","experiment","discovery","invention","nuclear",
        "evolution","innovation",
    ],
    "arctic_polar": [
        "arctic","antarctic","polar","penguin","polar bear","ice","glacier",
        "tundra","seal","walrus","narwhal","blizzard","permafrost",
    ],
    "jungle_rainforest": [
        "jungle","rainforest","amazon","tropical","parrot","monkey","jaguar",
        "gorilla","frog","chameleon","canopy","equatorial",
    ],
    "emotional_fiction": [
        "grateful","gratitude","kindness","kind stranger","pay it forward","paying it forward",
        "heartwarming","emotional story","emotional fiction","napkin","random act of kindness",
        "second chances","quiet miracles","human connection","touching story","tearjerker",
        "life changing","reunion","forgiveness","compassion","stranger bought","napkin note",
        "short story","reddit style story","narrated short film","pass it on",
    ],
}


def _detect_genre(title: str, chapter_texts: list[str]) -> str:
    combined = (title + " " + " ".join(chapter_texts)).lower()
    scores = {
        g: sum(1 for kw in kws if kw in combined)
        for g, kws in _GENRE_KW.items()
    }
    scores = {g: s for g, s in scores.items() if s}
    return max(scores, key=lambda g: scores[g]) if scores else "general"


# ─────────────────────────────────────────────────────────────────────────────
#  Per-genre creative ruleset (injected into the prompt)
# ─────────────────────────────────────────────────────────────────────────────

_GENRE_BLOCKS: dict[str, str] = {
    "deep_sea": """\
GENRE: DEEP-SEA / OCEAN DOCUMENTARY
Color grading:
  Wide depth/ocean establishing: Saturation -20→-35, Lightness -5→-10 (mystery, awe).
  Hero creature portrait: Saturation +15→+35 (creature pops). Lightness 0.
  Bioluminescent glow: Saturation +30→+50, Hue +5→+15 (push blue-green), Lightness +5.
  Hydrothermal vent: Hue +15→+25 (orange-warm), Saturation +20.
  Shock/death stat: Saturation -10→-20, Lightness -5→-15 (cold, clinical).
  Cute relief creature (Dumbo octopus etc.): Saturation +20→+40 (vivid pop).
  Outro/reflection: Saturation -30→-50 (desaturated, contemplative).
  Grade 15–25 images. Leave rest at (0,0,0).
Overlay colors: species_name=#44CCFF italic; stat(record)=#FFE100 bold; stat(danger)=#FF4444 bold; hook=#FFFFFF bold.
Canvas: #000000 or #0A0A1A.
Caption text_color_hex: #FFE100.
Transition rhythm:
  Atmospheric fades (700–1200ms) on very first and last image.
  Slow dissolves (400–600ms) at chapter endings.
  Snap cuts (80–180ms) for creature reveals and mid-chapter beats.
  Hard cuts (0–50ms) on shocking size/death facts.
  Impact SFX max ONCE (biggest fact). Silence on all atmospheric fades/reflection.
""",
    "reptiles_venomous": """\
GENRE: DANGEROUS REPTILES / VENOMOUS ANIMALS DOCUMENTARY
Color grading:
  Wide habitat establishing: Saturation -10→-20, Lightness -5 (moody).
  Hero creature portrait (snake head-on, pre-strike): Saturation +20→+40, Lightness +5.
  Strike/bite action: Saturation -5→-15, Lightness -10 (cold, clinical severity).
  Venom/LD50 stat image: Hue +5→+10 (yellow-warm), Saturation +15.
  Death/danger stat: Saturation -15, Lightness -15 (threat).
  Scale/pattern beauty shot: Saturation +25→+45, Lightness +5 (vivid).
  Outro: Saturation -20→-30, Lightness -5.
  Grade 15–20 images.
Overlay colors: species_name=#44CCFF italic; stat(danger/death)=#FF4444 bold; stat(rank/record)=#FFE100 bold; hook=#FF4444 bold.
Canvas: #000000.
Caption text_color_hex: #FFE100.
Transition rhythm:
  Aggressive snap cuts (80–150ms) throughout — tense documentary energy.
  Hard cuts (0–30ms) on bite reveals and ranking reveals (#1 deadliest).
  Impact SFX on the snake strike moment AND the #1 reveal (two uses allowed).
  Quick dissolves (200–350ms) within-chapter only (same snake, different angle).
  Slow dissolves (400–600ms) at chapter endings and outro.
  NEVER silence on ranking reveals — whoosh_large (0.9+).
""",
    "savanna_safari": """\
GENRE: SAVANNA / SAFARI WILDLIFE DOCUMENTARY
Color grading:
  Wide savanna establishing: Hue +5→+10 (warm golden), Saturation +10→+20.
  Hero predator portrait (lion, cheetah): Saturation +20→+35, Lightness +5.
  Action/hunt shots: Saturation +10→+20, Lightness -5 (slightly dramatic).
  Kill/death moment: Saturation -10, Lightness -10 (raw realism).
  Peaceful watering-hole: Saturation +10, Hue +5 (warm, serene).
  Sunset outro: Hue +10→+20, Saturation -10 (cinematic golden).
  Grade 12–20 images.
Overlay colors: species_name=#FFE100 italic warm; fact_callout=#FF8C00 bold; stat=#FFFFFF bold.
Canvas: #0A0505 (very dark warm black).
Caption text_color_hex: #FFE100.
Transition rhythm:
  Moderate snap cuts (120–200ms) in action sequences.
  Slow dissolves (400–600ms) at peaceful / reflective scenes.
  Atmospheric fades (700ms+) on wide cinematic sunset/dawn shots.
  Silence on atmospheric outro fades.
""",
    "space_cosmic": """\
GENRE: SPACE / COSMIC DOCUMENTARY
Color grading:
  Wide nebula/galaxy: Hue -10→-30 (cool purple-blue), Saturation +15→+30.
  Planet close-up: Saturation +20→+40. Lightness 0.
  Black hole / event horizon: Saturation -20→-40, Lightness -15 (crushing).
  Supernova / explosion: Hue +10→+20 (orange-warm), Saturation +30.
  Star-field wide: Saturation +5→+15, Lightness -5 (deep night).
  Outro: Saturation -10→-20, Lightness -5.
  Grade 15–25 images.
Overlay colors: object_name=#44CCFF italic letter_spacing=6; stat(distance/size)=#FFE100 bold; fact_callout=#FFFFFF bold.
Canvas: #000000 (absolute black — space).
Caption text_color_hex: #FFFFFF.
Transition rhythm:
  Slow ethereal dissolves (500–800ms) dominate — contemplative genre.
  Atmospheric fades (800–1200ms) for deep-space wide shots.
  Snap cuts (100–180ms) on size-comparison / timeline reveals.
  Hard cuts (0–50ms) very sparingly — single most shocking fact only.
  Silence on deep-space contemplation; whoosh_large on cosmic scale reveals.
""",
    "history": """\
GENRE: HISTORY DOCUMENTARY
Color grading:
  Ancient artifacts / ruins: Hue +15→+25 (sepia-amber), Saturation -10→-20 (aged).
  Battle / conflict: Saturation -15→-25, Lightness -10 (dark, gritty).
  Key figure portrait: Saturation +10→+20, Lightness +5.
  Map / diagram: Saturation -10 (neutral, informational).
  Triumph / victory: Saturation +15, Hue +10 (warm, triumphant).
  Outro: Saturation -20→-30, Hue +10 (timeless).
  Grade 12–20 images.
Overlay colors: period/entity name=#FFE100 italic (gold); fact_callout=#FF8C00 bold; stat=#FFFFFF bold.
Canvas: #0A0500 (very dark sepia-black).
Caption text_color_hex: #FFE100.
Transition rhythm:
  Moderate dissolves (300–500ms) as primary — gives gravitas.
  Slow dissolves (500–700ms) at epoch/era boundaries.
  Snap cuts (100–180ms) for battle reveals and shocking facts.
  Silence on reflection; whoosh_large on key historical reveals.
""",
    "science_tech": """\
GENRE: SCIENCE / TECHNOLOGY DOCUMENTARY
Color grading:
  Lab / microscope: Saturation -10→-20 (clean, clinical).
  Discovery / reveal: Saturation +10→+20, Lightness +5.
  "Wow" concept (quantum, AI viz): Hue -15→-25 (electric blue), Saturation +20→+35.
  Diagram / infographic: Saturation -15 (neutral).
  Outro: Saturation -10 (clean, modern).
  Grade 10–18 images.
Overlay colors: term_name=#44CCFF electric-blue italic; stat=#FFE100 bold; fact_callout=#FFFFFF bold.
Canvas: #000000 (high-tech black).
Caption text_color_hex: #44CCFF.
Transition rhythm:
  Snap cuts (80–150ms) primary — keeps intellectual energy high.
  Quick dissolves (200–300ms) on concept transitions.
  Hard cuts (0–50ms) on "mind-blowing" reveals.
  Impact SFX on single most mind-blowing fact. Silence on reflection.
""",
    "arctic_polar": """\
GENRE: ARCTIC / POLAR DOCUMENTARY
Color grading:
  Wide ice/snow establishing: Hue -15→-25 (cold blue), Saturation -10→-20.
  Hero creature (polar bear, penguin): Saturation +15→+30, Lightness +5.
  Hunt/survival action: Saturation +10, Lightness -5.
  Ocean/underwater: Hue -20→-30, Saturation +10.
  Outro: Saturation -25→-35 (cold, stark, poetic).
  Grade 12–20 images.
Overlay colors: species_name=#44CCFF icy italic letter_spacing=5; stat=#FFE100 bold.
Canvas: #000A1A (dark icy navy).
Caption text_color_hex: #FFFFFF.
Transition rhythm:
  Slow atmospheric dissolves (400–700ms) dominate — vast emptiness.
  Snap cuts on hunt moments and shocking survival facts.
  Atmospheric fades (700ms+) on wide establishing shots.
  Silence on reflection; whoosh_large on creature reveals.
""",
    "jungle_rainforest": """\
GENRE: JUNGLE / RAINFOREST DOCUMENTARY
Color grading:
  Wide canopy/jungle establishing: Hue -10→-20 (deep green), Saturation +10→+20.
  Colorful creature (frog, bird, chameleon): Saturation +30→+50, Lightness +5 (hyper vivid).
  Predatory action: Saturation -10, Lightness -10.
  Outro: Hue -10 (cool green), Saturation -10.
  Grade 15–20 images.
Overlay colors: species_name=#44FF88 tropical-green italic; fact_callout=#FFE100 bold; stat=#FF8C00 bold.
Canvas: #000D04 (very dark forest black).
Caption text_color_hex: #FFE100.
Transition rhythm:
  Quick dissolves (200–350ms) in dynamic sequences.
  Slow dissolves (400–600ms) at chapter transitions.
  Snap cuts on predator strikes and colour-reveals.
""",
    "emotional_fiction": """\
GENRE: EMOTIONAL FICTION / HUMAN-INTEREST NARRATIVE
This is a character-driven story about kindness, connection, or personal transformation —
NOT a nature/fact documentary. Do not apply "shocking record stat" energy here; the goal is
warmth, intimacy, and quiet emotional weight.
Color grading:
  Hardship/struggle moments: desaturate (-15 to -30), darken (-5 to -10) — cold, isolating.
  Kindness/connection moments: warm up (Hue +5→+15, Saturation +10→+25) — golden, intimate.
  Nostalgic memory/flashback beats: warm sepia (Hue +15→+25, Saturation -10→-15).
  The emotional peak (the kind act itself): gentle warmth, Lightness +5→+10 — soft, glowing,
  never cold/clinical the way a documentary "shock" grade would be.
  Outro/resolution: warm and settled (Hue +5→+10, Saturation +5→+15) — hopeful, not clinical.
  Grade 10–18 images — fewer than a nature documentary; let the warmth breathe, don't over-grade.
Overlay colors: quoted/resonant lines=#FFE1A8 warm gold, italic, understated — not bold stat callouts.
Canvas: #0A0704 (warm near-black, not a cold pure black).
Caption text_color_hex: #FFE1A8 (warm gold, intimate rather than high-energy documentary yellow).
Transition rhythm:
  Slow and quick dissolves dominate (300–600ms) — this is contemplative and character-driven,
  not an action/shock documentary. Reserve hard/snap cuts for genuine emotional gut-punches
  (a hard truth landing, a reveal) and use them rarely and deliberately.
  Atmospheric fades (700ms+) at chapter transitions marking time passing.
  Prefer silence or a soft whoosh_small over whoosh_large/impact — the emotional weight should
  come from the writing and the pause, not from a loud sound effect.
  Text overlays: use sparingly (2-5 per episode) for a single resonant quoted line per key
  beat, not documentary-style facts/stats — this content has no "record" callouts to make.
""",
    "general": """\
GENRE: GENERAL DOCUMENTARY
Color grading:
  Wide establishing: Saturation -10→-20 (moody, filmic).
  Hero subject portrait: Saturation +15→+30 (subject pops).
  Shock/dramatic: Saturation -10, Lightness -10 (cold, clinical).
  Relief/warm moment: Hue +5→+10, Saturation +10→+20.
  Outro: Saturation -20→-30 (contemplative).
  Grade 10–20 images.
Overlay colors: subject_name=#44CCFF italic; fact_callout=#FFE100 bold; stat_danger=#FF4444 bold.
Canvas: #000000.
Caption text_color_hex: #FFE100.
Transition rhythm:
  Snap cuts (80–180ms) standard energetic pacing.
  Quick dissolves (200–350ms) within-scene.
  Slow dissolves (400–600ms) at chapter endings.
  Atmospheric fades (700ms+) outro only.
  Silence on reflection; whoosh_large on reveals.
""",
}


# ─────────────────────────────────────────────────────────────────────────────
#  Episode brief builder
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
#  Media-mode detection (images-only / clips-only / mixed)
# ─────────────────────────────────────────────────────────────────────────────

def _detect_media_mode(images: list[dict]) -> str:
    """Return 'images_only', 'clips_only', or 'mixed' based on what media
    types are present in the episode's media list."""
    if not images:
        return "images_only"
    has_clips  = any(i.get("media_type") == "video" for i in images)
    has_stills = any(i.get("media_type") != "video" for i in images)
    if has_clips and has_stills:
        return "mixed"
    if has_clips:
        return "clips_only"
    return "images_only"


def _build_episode_brief(state: AgentState) -> str:
    meta          = state.get("meta", {})
    chapters      = state.get("chapters", [])
    images        = state.get("images", [])
    image_timings = state.get("image_timings", {})
    flagged       = state.get("flagged_images", [])
    wav_durations = state.get("wav_durations", [])

    total_dur_us = sum(wav_durations) if wav_durations else 0
    total_sec    = total_dur_us / 1_000_000

    n_clips  = sum(1 for i in images if i.get("media_type") == "video")
    n_stills = len(images) - n_clips

    lines = [
        f"VIDEO TITLE: {meta.get('video_title', 'Unknown')}",
        f"EPISODE:     {meta.get('episode', '?')}",
        f"DURATION:    {total_sec:.1f}s ({total_sec/60:.1f} min)",
        f"CHAPTERS:    {len(chapters)}",
        f"MEDIA ITEMS: {len(images)}  ({n_clips} video clips, {n_stills} still images)",
        f"FLAGGED:     {flagged or 'None'} (interpolated timing — note in plan)",
        "",
        "=" * 60,
        "CHAPTERS + SCRIPT (full narration text)",
        "=" * 60,
    ]

    ch_cursor_us = 0
    for i, ch in enumerate(chapters):
        ch_dur = wav_durations[i] if i < len(wav_durations) else 0
        lines.append(
            f"\n[Chapter {ch['number']}] {ch['name'].replace('_', ' ').upper()}  "
            f"({ch_cursor_us/1e6:.1f}s – {(ch_cursor_us+ch_dur)/1e6:.1f}s, "
            f"duration={ch_dur/1e6:.1f}s)"
        )
        lines.append(ch.get("text", "").strip())
        ch_cursor_us += ch_dur

    lines += [
        "",
        "=" * 60,
        "MEDIA TIMELINE (READ-ONLY — do NOT change these timings)",
        "=" * 60,
    ]

    for img in images:
        num    = img["number"]
        is_vid = img.get("media_type") == "video"
        label  = img.get("clip_label", f"{num}")
        kind   = "[VIDEO CLIP]"
        icon   = "🎬" if is_vid else "🖼 "
        timing = image_timings.get(num) or image_timings.get(str(num))
        if timing:
            start_s = timing[0] / 1_000_000
            dur_s   = timing[1] / 1_000_000
            flag    = " ⚠️ INTERPOLATED" if num in flagged else ""
            if is_vid:
                lines.append(f"{icon} {kind} {label:>6}  (internal #{num})  |  "
                             f"{start_s:>7.2f}s  +  {dur_s:.2f}s{flag}")
            else:
                lines.append(f"{icon} [STILL IMAGE] {num:>3}                  |  "
                             f"{start_s:>7.2f}s  +  {dur_s:.2f}s{flag}")
            lines.append(f"  SCRIPT: {img.get('script', '')[:140]}")
            lines.append(f"  PROMPT: {img.get('prompt', '')[:110]}")
        else:
            if is_vid:
                lines.append(f"{icon} {kind} {label:>6}  (internal #{num})  |  timing unknown")
            else:
                lines.append(f"{icon} [STILL IMAGE] {num:>3}                  |  timing unknown")
            lines.append(f"  SCRIPT: {img.get('script', '')[:140]}")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
#  Resource-library injection
# ─────────────────────────────────────────────────────────────────────────────

_RESOURCE_CATEGORIES = [
    ("TRANSITIONS",           "transitions"),
    ("TEXT-IN ANIMATIONS",    "text_animations_in"),
    ("TEXT-OUT ANIMATIONS",   "text_animations_out"),
    ("VIDEO EFFECTS",         "video_effects"),
    ("FILTERS",               "filters"),
    ("COLOR CURVES",          "color_curves"),
    ("AUDIO EFFECTS",         "audio_effects"),
]


def _render_available_resources() -> str:
    """Render the current resource_library.json contents so the LLM only ever
    picks real, captured names. Grows automatically as the library grows —
    zero prompt-hardcoding per new captured item."""
    lines = [
        "━━ AVAILABLE RESOURCES (choose names ONLY from these lists — an empty list means",
        "that capability hasn't been captured yet, so omit that field entirely rather than",
        "inventing a name) ━━",
    ]
    for label, category in _RESOURCE_CATEGORIES:
        names = available_names(category)
        lines.append(f"{label}: {', '.join(names) if names else '(none captured yet — omit this field)'}")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
#  Prompt builder
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
#  Media-mode adaptive prompt blocks
# ─────────────────────────────────────────────────────────────────────────────

_MEDIA_MODE_BLOCKS: dict[str, str] = {
    "images_only": """\
━━ MEDIA TYPE: STILL IMAGES ONLY ━━
This episode uses Google Flow–generated STILL IMAGES only. All editorial rules
apply in full — Ken Burns zooms, color grades, clip motions, clip speeds, and
image_zooms are MANDATORY for every still image. Use every image number from
the MEDIA TIMELINE below.
""",
    "clips_only": """\
━━ MEDIA TYPE: VIDEO CLIPS ONLY ━━
This episode uses Flow-generated VIDEO CLIPS only — there are NO still images.
Video clips play as natural footage (muted, no Ken Burns zoom applied by CapCut).
THEREFORE you MUST follow these adjusted rules:
  • image_zooms     — STILL REQUIRED (one entry per clip, for builder compliance).
                      Set direction="static", zoom_start=1.0, zoom_end=1.0,
                      rotation_drift_deg=0.0, pan_x=0.0, pan_y=0.0 for EVERY clip.
                      Do NOT attempt artistic Ken Burns on video clips — they play
                      as raw footage; the zoom field is technical, not creative here.
  • color_grades    — OMIT entirely (video footage colour is baked in).
  • clip_motions    — OMIT entirely (clips have no fade-in/out override).
  • clip_speeds     — OMIT entirely (clips play at their recorded speed).
  • transitions     — REQUIRED as normal (N clips = N-1 transitions). SFX rules apply.
  • text_overlays   — REQUIRED as normal (6-12 per episode).
  • audio_fades     — REQUIRED as normal.
  • audio_volumes   — REQUIRED as normal.
  • emotional_beats — REQUIRED as normal (one per chapter).
  • caption_style / canvas_style — REQUIRED as normal.
  • editor_brief / pacing_arc / narrator_note — REQUIRED as normal.
In the MEDIA TIMELINE below, items marked 🎬 [VIDEO CLIP] are Flow video clips.
Reference them by their INTERNAL NUMBER (e.g. 901, 902…) in all plan fields.
""",
    "mixed": """\
━━ MEDIA TYPE: MIXED (STILL IMAGES + VIDEO CLIPS) ━━
This episode has BOTH Flow-generated still images AND video clips.
Apply these DYNAMIC rules:
  • Items marked 🖼  [STILL IMAGE] → apply ALL normal still-image rules:
    Ken Burns zooms, color grades, clip motions, clip speeds as warranted.
  • Items marked 🎬 [VIDEO CLIP]  → clips play as raw footage (muted). For these:
    - image_zooms: REQUIRED (one entry per clip). Use direction="static",
      zoom_start=1.0, zoom_end=1.0, rotation_drift_deg=0.0, pan_x=0.0, pan_y=0.0.
    - color_grades: DO NOT include entries for video clip numbers.
    - clip_motions: DO NOT include entries for video clip numbers.
    - clip_speeds:  DO NOT include entries for video clip numbers.
  • transitions, text_overlays, audio_fades, audio_volumes, emotional_beats,
    caption_style, canvas_style, editor_brief, pacing_arc, narrator_note —
    all REQUIRED as normal for the full episode.
  • The pacing arc treats clips and stills equally as timeline beats — a
    snap cut INTO a clip is identical to a snap cut INTO a still; the only
    difference is that the clip has no Ken Burns motion.
Reference ALL items (clips AND stills) by their INTERNAL NUMBER in plan fields.
""",
}


def _build_prompt(brief: str, genre_block: str, corrective_note: str = "",
                  media_mode: str = "images_only") -> str:
    """Build the full Senior Editor prompt. ``corrective_note`` (if non-empty) is
    appended as the very last thing the model reads — after the episode brief —
    so a validation-retry correction stays freshest in context."""

    media_block = _MEDIA_MODE_BLOCKS.get(media_mode, _MEDIA_MODE_BLOCKS["images_only"])

    corrective_block = (
        "\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "CORRECTIVE NOTE — YOUR PREVIOUS PLAN FAILED VALIDATION:\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{corrective_note}\n"
        if corrective_note else ""
    )

    return f"""You are the SENIOR VIDEO EDITOR and POST-PRODUCTION SUPERVISOR of a premium factual documentary YouTube channel with 10M+ subscribers. You have 20 years of experience cutting award-winning content in the style of Planet Earth, Blue Planet II, Our Planet, and the best educational YouTube channels (Kurzgesagt, Wendover, Real Science).

{media_block}

Your philosophy: every frame, every cut, every text overlay, every SFX choice must be intentional. Generic editing is career-ending. You read the script deeply and let the WORDS dictate every creative decision.

You have FULL CONTROL over these schema sections — every field in each section MUST be populated:
  image_zooms (mandatory for ALL images) | color_grades (15-25 images) | clip_motions (~30% of images)
  transitions (N-1, one per cut) | audio_fades | audio_volumes | text_overlays (6-12)
  caption_style | canvas_style | emotional_beats (one per chapter) | clip_speeds (0-4, only when justified)
  editor_brief | pacing_arc | narrator_note

━━ PACING ARC (7-beat structure, apply to every episode) ━━
1. HOOK (0–45s): Grab the viewer in 3 seconds. Hard/snap cuts, aggressive zoom-in, loud SFX. Burning question.
2. BUILD: Each chapter escalates complexity. Zoom intensity increases. Quick dissolves dominate.
3. ESCALATION: Energy peaks. Snap cuts + hard cuts cluster. Facts hit fast.
4. PEAK: Single most disturbing/shocking/record moment. Hardest cut (0–30ms). SILENCE — no SFX. Static zoom OR max push. MAX ONCE per episode.
5. REFLECTION: Slow dissolve (500–700ms) immediately after PEAK. SFX OFF. One beat of calm.
6. RELEASE: Lighter, faster chapter. Brief relief. Medium snap cuts. Lighter SFX.
7. OUTRO: Wide zoom-outs. Atmospheric fades (800ms+). SFX OFF. End on wonder.

━━ PEAK TIMING CONSTRAINT ━━
The PEAK moment (beat 4) MUST land between 55% and 75% of total episode runtime (see
DURATION in the episode brief below). Before assigning which chapter/image carries the
"peak" emotional beat, calculate that window and identify which chapter falls inside it.
Give the peak's structural treatment (silence, hardest cut, static-or-max zoom) to the
most shocking moment within that window — never force a moment outside 55-75% to carry
the peak treatment just because it is the most dramatic fact in the whole episode.

━━ KEN BURNS ZOOM (mandatory for every image) ━━
The camera is ALWAYS moving — this is a full, confident push, not a subtle drift. Motion is
smoothed automatically by the builder (eased ease-in/out), so favor the FULLER end of these
ranges rather than the timid end; a barely-there zoom reads as a mistake, not restraint.
direction="in" (zoom_start < zoom_end): Tension, push toward subject.
  USE ON: close-ups of eyes, teeth, venom glands, predator reveals, record stats.
  Scale: 1.0→1.15 subtle (close-ups only, use sparingly) | 1.0→1.30 STANDARD/DEFAULT — use for
  most images | 1.05→1.40 dramatic (≤3 per episode).
direction="out" (zoom_start > zoom_end): Reveal, scale, grandeur, release.
  USE ON: wide establishing shots, chapter endings, outro, size-comparison reveals.
  Scale: 1.30→1.0 STANDARD/DEFAULT — use for most images | 1.45→1.05 big reveal | 1.5→1.0 epic
  pull-back (≤2 per episode).
direction="static": The single most shocking fact. No movement. Silence. MAX ONCE per episode.
  zoom_start = zoom_end (e.g. both 1.15)

rotation_drift_deg:
  0.0 = all portraits, detail close-ups, face/eye shots (NEVER rotate a face)
  ±0.3–0.6 = wide habitat shots (organic handheld life)
  ±0.7–1.2 = action/movement shots
  ±1.3–2.0 = max drama (≤2 per episode, alternate +/- directions)

pan_x:
  0.0 = default (all close-ups, portraits, stats)
  ±0.05–0.12 = wide landscape panning (alternate directions each wide shot)
  ±0.15–0.25 = strong horizontal glide (ultra-wide habitat only)

pan_y:
  0.0 = default
  ±0.05–0.10 = tall creature shots (vertical reveal)

━━ VARIETY ENFORCEMENT (no metronomic repetition) ━━
NEVER assign the same (direction, zoom_start, zoom_end) triple to two consecutive
images. If image N used direction="in" with a given scale range, image N+1 must either
change direction or shift the scale range by at least 0.05.
ALTERNATE the sign of pan_x and rotation_drift_deg between consecutive images that both
use a non-zero value — never the same sign twice in a row.
Spread fade_duration_ms values across the allowed range within each transition category
— do not reuse the exact same number (e.g. 150ms) for every snap cut in the episode.

━━ TRANSITIONS (N images = exactly N-1 transitions) ━━
HARD CUT (0–30ms): Strike/bite action, ranking reveal, death stat, shock number. SFX 0.9+.
SNAP CUT (80–160ms): Standard energetic pacing. SFX 0.6–0.8. sfx_enabled=True.
QUICK DISSOLVE (200–350ms): Within same creature/chapter. SFX 0.4–0.6. sfx_enabled=True.
SLOW DISSOLVE (400–700ms): Chapter endings, emotional transitions. sfx_enabled=MUST BE False. sfx_type="silence".
ATMOSPHERIC FADE (750–1200ms): Outro only. sfx_enabled=MUST BE False. sfx_type="silence".

RULE: sfx_enabled=False is MANDATORY when fade_duration_ms >= 400 OR sfx_type=="silence".
sfx_duration_ms: 600–800 fast whoosh | 800–1200 full impact whoosh | 1500–2500 for impact type only.
RHYTHM: Never more than 4 snap/hard cuts in a row without at least one dissolve.

━━ SFX SELECTION ━━
whoosh_large (vol 0.8–1.0): Creature reveals, chapter openers, ranking announcements.
whoosh_small (vol 0.5–0.7): Standard mid-chapter pacing cuts.
impact (vol 0.9–1.0): Single most dangerous/mind-blowing fact. MAX ONCE (twice for reptile/danger genre).
silence: PEAK moment, all slow dissolves, outro. Silence lands HARDEST — deploy it like a weapon.

━━ COLOR GRADING (15–25 images per episode minimum) ━━
WIDE ESTABLISHING shots: desaturate (−15 to −30), darken (−5 to −10). Awe and mystery.
HERO CREATURE PORTRAITS: boost saturation (+20 to +45). Lightness 0 to +5. Subject pops.
SHOCK/DEATH STATS: desaturate (−10 to −25), darken (−10 to −15). Cold, clinical.
BIOLUMINESCENT/VIVID CREATURES: saturation +35 to +55. Push hue toward creature's key color.
OUTRO/REFLECTION: desaturate (−25 to −45). Contemplative, poetic.
Hue guide: negative = cooler/bluer. Positive = warmer/amber-green.
Leave most lightness at 0 — only deviate for genuine exposure correction.

━━ CLIP MOTIONS (~30% of images) ━━
fade_in_us:
  300,000: ALWAYS on the very first image (episode open).
  150,000–250,000: Chapter openers (first image of each new chapter) — gentle breath-in.
  100,000–150,000: Images immediately after a slow dissolve transition.
  0: Everything else (transitions handle the cut).
fade_out_us:
  0: Almost always. Only set on last image of episode.
  150,000–300,000: Last image only — graceful close to black.
DO NOT set fade_in on images following hard cuts or snap cuts — it destroys the impact.
EXCEPTION: for a shock/reveal image immediately after a hard cut, a very short
fade_in_us of 60,000–100,000 ("flash-in") is allowed and encouraged — it reads as a
snap-reveal rather than a soft breath-in. Never use a longer fade_in here.

━━ SPEED RAMPING (clip_speeds — 0 to 4 per episode) ━━
USE SPARINGLY. Speed changes are cinematic punctuation — overuse kills the effect.
speed=0.5 (slow-mo): The STRIKE moment (snake bite, predator lunge), extreme beauty detail close-up.
  Use ONLY when the narration says something like "in a fraction of a second" or "in slow motion".
speed=0.75 (subtle slow): Suspenseful approach, creature moving through water/air.
  Use when the narration is building tension to a reveal.
speed=1.5 (slight fast): Time-lapse feel for environmental wide shots, busy markets, swarming insects.
speed=2.0 (double speed): Explicit time-lapse — day-to-night, seasons changing, busy environments.
NEVER use speed ramping on: stat images, any image with an active text overlay.
NEVER use speed ramping on more than 4 images per episode.
If no image clearly calls for speed change, leave clip_speeds EMPTY. Do not force it.

━━ AUDIO FADES ━━
Chapter 01: fade_in_ms=300 (NON-NEGOTIABLE).
Last chapter: fade_out_ms=350 (NON-NEGOTIABLE).
Any chapter after reflection beat: fade_in_ms=200.
All others: 0, 0.

━━ TEXT OVERLAYS (6–12 per episode, NEVER stack two simultaneously) ━━
OVERLAY TYPES:
species_name: italic=True, letter_spacing=+5 to +8, bold=False, stroke_width=0.07, has_shadow=True, background=True, background_alpha=0.55–0.65, font_size=7.5–8.5, position_y=0.30–0.33, background_round_radius=0.5.
fact_callout: bold=True, stroke_width=0.09, has_shadow=True, background=True, background_alpha=0.65–0.72, font_size=8.5–10.0, position_y=0.28–0.35, background_round_radius=0.3.
did_you_know: bold=False, stroke_width=0.08, has_shadow=True, background=True, background_alpha=0.60–0.68, font_size=8.0–9.5, position_y=0.28–0.35, background_round_radius=0.3.
stat: bold=True, stroke_width=0.10, has_shadow=True, background=True, background_alpha=0.68–0.78, font_size=9.5–12.0, position_y=0.28–0.38, background_round_radius=0.0 (raw impact, no radius).
hook: bold=True, animation_out=True, background=False, has_shadow=True, font_size=9.0–10.5, position_y=−0.30 to −0.40 (upper screen), shadow_distance=0.06.

NO EMOJI, ever. No decorative symbols, no exclamation-mark spam. Clean, confident documentary
caption tone — the words alone should carry the weight.
  species: "Carcharodon carcharias" | stat: "Fastest land animal: 70 mph" or "Kills 3 humans per year"
  hook: "What happens next will disturb you" | fact: "Venom 15x more potent than a cobra's"

TIMING: overlay start_us must be 300,000–600,000µs AFTER the image's start_us (visual first).
DURATION: species = 2,500,000–3,000,000µs | facts = 3,000,000–4,500,000µs | stats = 3,500,000–5,000,000µs | hooks = 2,000,000–2,500,000µs.
shadow_distance: 0.04 standard. 0.06 for small text on busy footage.

PROFESSIONAL TIMING (text_style.animation_duration_ms): the entrance/exit animation itself
should run 1,500–2,000ms, not faster — a sub-800ms snap reads as amateur/jarring. This is a
signature marker of professional documentary editing (Vox/Johnny Harris/Magnates Media style).

━━ NARRATION-SYNC PRECISION ━━
Before setting an overlay's start_us, find the EXACT script sentence spoken at that
timestamp using the IMAGE TIMELINE section of the brief below (each image lists its
start_s/dur_s and SCRIPT text). The overlay text MUST paraphrase or quote the fact
being spoken at that moment — not a fact from elsewhere in the chapter. If the relevant
name/fact is not spoken within ±2s of an image's timestamp, place the overlay on a
different image where it IS spoken instead.

━━ OVERLAY COLLISION PREVENTION ━━
RULE: No two overlays may be on screen at the same time. For each overlay, verify:
  end_us = start_us + duration_us
  The next overlay's start_us MUST be >= this overlay's end_us.
Sort overlays chronologically before checking. If two would collide, end the earlier one sooner
or push the later one's start_us later. A gap of 200,000µs between overlays is the minimum.
NEVER place a text overlay within the first 300,000µs of an image (viewer sees visual first).
NEVER place a text overlay within the last 200,000µs of an image (it will be cut off by the transition).

━━ AUDIO VOLUME ARC ━━
Only include chapters that deviate from 1.0. MAX 3 overrides per episode.
  HOOK (if script is very short/punchy and sounds quiet): 1.05–1.10.
  REFLECTION/OUTRO chapters: 0.80–0.90 (emotional intimacy, softer delivery).
  PEAK chapter: 1.0 always (silence does the work, not louder voice).

━━ GLOBAL EPISODE STYLE ━━
caption_style: font_size=7.0, animated=True, position_y=0.35, text_color_hex=#FFE100, stroke_color_hex=#000000, stroke_width=0.09, has_shadow=True.
canvas_style: background_color_hex per genre block, background_blur=0.0 always.

{_render_available_resources()}

━━ DOCUMENTARY TECHNIQUE PLAYBOOK (reach for these when the content calls for it) ━━
ARCHIVAL FILM LOOK — narration covers historical/past events: desaturate + darken via
  color_grades (existing HSL tool), plus a "video_effects" grain/vignette on the image if
  one is available in AVAILABLE VIDEO EFFECTS above (omit if none captured yet).
ON-SCREEN RESEARCH — narration references data/screens/documents/statistics being read:
  use a stronger Ken Burns pan/zoom (image_zooms) across the image to simulate a researcher
  scanning a document; optionally add an overlay_layers entry with layer_role="pip" for a
  small inset of the key detail.
SWITCH FOCUS — contrasting two subjects/ideas in one beat: two overlay_layers entries on
  the same image_number, one representing each subject; requires a captured mask/blur in
  AVAILABLE VIDEO EFFECTS to fully rack-focus — approximate with position/opacity alone if
  those aren't captured yet.
TEXTURE OVERLAY — for screen-recording-style or software-demo images: an overlay_layers
  entry with layer_role="texture_overlay", opacity 0.15-0.30, to add a tactile film-grain
  feel (only works if a texture file is configured — omit if it has no visible effect).
PARALLAX DEPTH — for ONE single striking hero image that deserves extra weight: 2
  overlay_layers entries on it with layer_role="parallax_bg"/"parallax_fg", each with its
  own zoom_start/zoom_end/pan_x at a DIFFERENT rate than the base image_zooms entry, to
  create a 3D-ish depth illusion. Use at most once per episode — this is a signature moment,
  not a default treatment.
PROFESSIONAL TIMING — see the TEXT OVERLAYS section above: animation_duration_ms 1500-2000.
These are OPPORTUNITIES, not requirements — use each at most once or twice per episode, only
where the script content genuinely calls for it. Overusing any one of them reads as gimmicky.

━━ GENRE-SPECIFIC RULES (auto-detected from this episode's content) ━━
{genre_block}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
CRITICAL NON-NEGOTIABLE RULES (violating any = plan rejected):
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[MECHANICALLY ENFORCED — an automated check runs after you submit. A violation triggers
one automatic retry with a corrective note; a second violation hard-stops the whole
pipeline before anything is built. Get these exactly right the first time.]
1. image_zooms: ONE entry for EVERY SINGLE IMAGE — no image may be skipped.
2. transitions: N images = exactly N-1 transitions. Every cut must have a transition.
3. emotional_beats: ONE entry per chapter — no chapter may be skipped.
4. audio_fades: Chapter 01 MUST have fade_in_ms=300. Last chapter MUST have fade_out_ms=350.
5. text_overlays: NO two overlays may overlap in time. Check every pair. Gap of ≥200,000µs required.

[SELF-POLICED — not mechanically checked; hold yourself to these via the Professional
Quality Gate below]
6. Image TIMING (start_us, duration_us) is READ-ONLY. Never change it. Only write creative decisions around it.
7. Every reasoning field MUST reference the ACTUAL SCRIPT TEXT of that moment. "Good for pacing" = REJECTED.
8. Text overlays must NEVER contain emoji or decorative symbols — plain, clean text only.
9. sfx_enabled MUST be False when fade_duration_ms >= 400 or sfx_type == 'silence'.
10. clip_motions: Include for episode first image, all chapter-opening images, and images after slow dissolves.
11. color_grades: Minimum 15 graded images per episode. Every WIDE SHOT must have a grade.
12. editor_brief + pacing_arc + narrator_note: MUST reference the specific title, creatures, and facts of THIS episode.
13. clip_speeds: NEVER apply to stat images. Max 4 per episode. Leave empty if no clear cinematic justification.
14. The PEAK moment must land 55-75% of total runtime (see PEAK TIMING CONSTRAINT above).
15. No metronomic repetition (see VARIETY ENFORCEMENT above).

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
PROFESSIONAL QUALITY GATE (verify before submitting):
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
✓ Would a Planet Earth editor be proud of this cut? If not, revise.
✓ Does the pacing have a real 7-beat arc, or is it flat? Flat = REJECTED.
✓ Are there exactly N-1 transitions for N media items?
✓ Is SILENCE used at the PEAK moment? If not, why?
✓ Is every overlay free of emoji/decorative symbols and has full text_style configured?
✓ Are chapter 01 audio fade-in and last chapter fade-out both set?
✓ Are audio_volumes used to differentiate the emotional arc (softer outro)?
✓ Is canvas_style background_color_hex matched to the genre palette?
✓ Is every reasoning field specific to the SCRIPT TEXT, not generic boilerplate?
✓ Are all text overlays non-overlapping in time? (Check start_us + duration_us for each pair)
✓ Does the edit feel rhythmically alive — not metronomic? Vary the cut lengths!
✓ Does the PEAK land within 55-75% of total runtime?
✓ Do you have at least 6 text overlays?
{'✓ Have you set direction=static zoom=1.0 for ALL video clips (no Ken Burns on footage)?' if media_mode == 'clips_only' else ''}{'✓ For STILL IMAGES: Ken Burns zoom on every still, color_grades >= 15, clip_motions on openers.' if media_mode == 'images_only' else ''}{'✓ MIXED: stills get Ken Burns + grades; clips get static zoom only. Correct for each item?' if media_mode == 'mixed' else ''}
✓ Does every image_zooms entry cover ALL media items (clips AND stills, by INTERNAL number)?

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
EPISODE BRIEF (read every word before generating):
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{brief}
{corrective_block}"""


# ─────────────────────────────────────────────────────────────────────────────
#  Node
# ─────────────────────────────────────────────────────────────────────────────

def capcut_plan_node(state: AgentState) -> dict:
    episode_root = Path(state["episode_root"])
    logger       = Logger(episode_root / "agent_log.txt")

    logger.info("capcut_plan_node: building episode brief…")
    brief = _build_episode_brief(state)

    # Auto-detect genre for adaptive creative guidelines
    meta      = state.get("meta", {})
    chapters  = state.get("chapters", [])
    images    = state.get("images", [])
    title     = meta.get("video_title", "")
    ch_texts  = [ch.get("text", "") for ch in chapters]
    genre     = _detect_genre(title, ch_texts)
    genre_block = _GENRE_BLOCKS.get(genre, _GENRE_BLOCKS["general"])
    logger.info(f"capcut_plan_node: detected genre → '{genre}'")

    # Detect what type of media is in this episode so the prompt adapts
    media_mode = _detect_media_mode(images)
    logger.info(f"capcut_plan_node: media mode → '{media_mode}'  "
                f"({sum(1 for i in images if i.get('media_type')=='video')} clips, "
                f"{sum(1 for i in images if i.get('media_type')!='video')} stills)")

    # Verify brief injection (log first 200 chars to confirm episode data is present)
    logger.info(f"capcut_plan_node: brief preview → {brief[:200]!r}")

    plan_model = getattr(config, "GEMINI_PLAN_MODEL", "gemini-2.5-pro")
    api_key    = config.GEMINI_API_KEYS[0] if config.GEMINI_API_KEYS else None

    llm = ChatGoogleGenerativeAI(
        model=plan_model,
        temperature=0.9,
        google_api_key=api_key,
    ).with_structured_output(EditPlan)

    corrective_note = state.get("plan_retry_note", "")
    plan_path = episode_root / "edit_plan.json"
    if plan_path.exists() and not corrective_note:
        try:
            with plan_path.open("r", encoding="utf-8") as f:
                cached_plan = json.load(f)
            cached_violations = validate_edit_plan(cached_plan, images, chapters)
            if not cached_violations:
                logger.info(f"capcut_plan_node: using existing valid {plan_path.name} from disk — skipping LLM generation")
                return {
                    "edit_plan":       cached_plan,
                    "plan_violations": [],
                    "current_phase":   "plan",
                }
        except Exception as read_exc:
            logger.warn(f"capcut_plan_node: could not load existing plan: {read_exc}")

    if corrective_note:
        logger.info("capcut_plan_node: retrying with corrective note from previous validation failure.")
    prompt = _build_prompt(brief, genre_block, corrective_note, media_mode=media_mode)

    logger.info(f"capcut_plan_node: invoking {plan_model} Senior Editor…")
    try:
        edit_plan: EditPlan = llm.invoke(prompt)
        plan_dict = edit_plan.model_dump()
        plan_dict = auto_fix_overlay_overlaps(plan_dict)
        # Locked style rules (no letter spacing, swoosh-only transitions, two
        # zoom presets) applied deterministically so the approval UI shows
        # exactly what will be built.
        plan_dict = enforce_style_rules(plan_dict)
        # Mandatory boundary fades (ch01 fade-in, last-chapter fade-out) are
        # mechanically guaranteed rather than left to LLM discipline — for
        # shorts the single chapter needs BOTH, which the LLM often misses.
        plan_dict = auto_fix_audio_fades(plan_dict, len(chapters))
        logger.info(
            f"capcut_plan_node: plan ready — "
            f"{len(plan_dict['image_zooms'])} zoom decisions, "
            f"{len(plan_dict['transitions'])} transitions, "
            f"{len(plan_dict['text_overlays'])} overlays, "
            f"{len(plan_dict.get('emotional_beats', []))} emotional beats, "
            f"{len(plan_dict.get('clip_speeds', []))} speed ramps"
        )
        # Atomic write: app.py's Streamlit UI reads this same file (status
        # checks + the approval panel), running as a separate process that
        # can poll/reload at any moment. Writing in place would let it observe
        # a truncated/partial file mid-dump for a large plan and crash on an
        # empty JSON payload — write to a temp file, then atomically replace.
        plan_path = episode_root / "edit_plan.json"
        tmp_path = plan_path.with_suffix(".json.tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(plan_dict, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, plan_path)
        logger.info(f"capcut_plan_node: saved → {plan_path.name}")
    except Exception as exc:
        logger.error(f"capcut_plan_node: LLM failed: {exc}")
        return {
            "edit_plan":     None,
            "current_phase": "plan",
            "errors": state.get("errors", []) + [f"capcut_plan_node: {exc}"],
        }

    violations = validate_edit_plan(plan_dict, images, chapters)
    if violations:
        logger.warn(f"capcut_plan_node: plan failed validation with {len(violations)} violation(s):")
        for v in violations:
            logger.warn(f"  [{v['rule']}] {v['message']}")
    else:
        logger.info("capcut_plan_node: plan passed validation.")

    return {
        "edit_plan":       plan_dict,
        "plan_violations": violations,
        "current_phase":   "plan",
    }


def capcut_plan_retry_node(state: AgentState) -> dict:
    """Runs when the previous plan failed validation. Builds a corrective note
    and increments the retry counter; the graph then routes back to
    capcut_plan_node to regenerate with that note injected into the prompt."""
    episode_root = Path(state["episode_root"])
    logger       = Logger(episode_root / "agent_log.txt")

    violations  = state.get("plan_violations", [])
    retry_count = state.get("plan_retry_count", 0) + 1
    note        = format_violations_for_prompt(violations)
    logger.info(f"capcut_plan_retry_node: retry #{retry_count} — re-invoking Senior Editor with corrective note.")

    return {
        "plan_retry_note":  note,
        "plan_retry_count": retry_count,
        "current_phase":    "plan",
    }
