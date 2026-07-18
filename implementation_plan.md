# God-Level CapCut Agent — Full Feature Audit & Upgrade Plan

Complete audit of the CapCut editing agent to ensure granular control over every feature, fix critical bugs, and upgrade the planning prompt for maximum professional output.

## User Review Required

> [!CAUTION]
> **CRITICAL BUG FOUND — Your agent is flying BLIND.** The prompt in `capcut_plan.py` uses Python f-string syntax, but `{{genre_block}}` and `{{brief}}` are **double-braced**, which in Python f-strings produces the **literal text** `{genre_block}` and `{brief}` instead of injecting the actual values. **The LLM currently receives ZERO episode data (no chapters, no scripts, no timings, no genre rules).** Every edit plan produced until now has been generated without any context about the actual video.

> [!WARNING]
> **Model is `gemini-3.1-flash-lite`** — A lite model is being used as the "Senior Video Editor". This directly contradicts the config comment "use best available model" and dramatically limits the quality of creative decisions the agent can make. Should be `gemini-2.5-pro` or `gemini-2.5-flash` at minimum.

> [!WARNING]
> **All SFX types play the same sound.** The schema supports `whoosh_large`, `whoosh_small`, `impact`, and `silence`, but `config.py` never defines the variant SFX file paths (`CAPCUT_SFX_PATH_WHOOSH_LARGE`, etc.). The builder falls back to the single prototype whoosh for every SFX type. The LLM's carefully chosen SFX types are ignored.

## Open Questions

> [!IMPORTANT]
> 1. **Which model do you want for the Senior Editor planner?** Options: `gemini-2.5-pro` (best quality, slower, more expensive) or `gemini-2.5-flash` (good quality, faster). Previous conversations indicate you wanted `gemini-2.5-pro`.
> 2. **Do you have different SFX audio files** (whoosh_small.wav, impact.wav) that we can configure paths for? If not, I'll set it up so it's easy for you to drop them in later.
> 3. **Do you want background music support** added to the agent? (Would need BGM audio files and a new track in the builder.)

---

## Full Feature Audit Results

### ✅ Features Agent Controls (Working Correctly)

| Feature | Schema | Builder | Status |
|---------|--------|---------|--------|
| Ken Burns Zoom (scale X/Y) | `ImageZoomDecision` | `_motion_keyframes` | ✅ Full control |
| Rotation Drift | `rotation_drift_deg` | `KFTypeRotation` | ✅ Full control |
| Pan X/Y Camera Drift | `pan_x`, `pan_y` | `KFTypePositionX/Y` | ✅ Full control |
| Zoom Direction (in/out/static) | `direction` field | `_zoom_params_from_plan` | ✅ Full control |
| HSL Color Grading per Image | `ColorGrade` | HSL companion patching | ✅ Full control |
| Alpha Fade-In/Out per Clip | `ClipMotion` | `_alpha_keyframes` | ✅ Full control |
| Transition Cross-Fade Duration | `TransitionDecision` | Transition material | ✅ Full control |
| SFX Enable/Disable per Cut | `sfx_enabled` | `_build_sfx` | ✅ Full control |
| SFX Volume per Cut | `sfx_volume` | `_build_sfx` | ✅ Full control |
| SFX Duration per Cut | `sfx_duration_ms` | `_build_sfx` | ✅ Full control |
| Audio Volume per Chapter | `AudioVolume` | `_build_audio` | ✅ Full control |
| Audio Fade-In/Out per Chapter | `AudioFade` | Alpha keyframes on audio | ✅ Full control |
| Text Overlays (full styling) | `TextOverlay` + `OverlayTextStyle` | `_build_text_overlays` | ✅ Full control |
| Overlay Text Color | `text_color_hex` | `_hex_to_rgb01` | ✅ Full control |
| Overlay Stroke | `stroke_color_hex`, `stroke_width` | Content JSON strokes | ✅ Full control |
| Overlay Shadow | `has_shadow`, `shadow_alpha`, `shadow_distance` | Material properties | ✅ Full control |
| Overlay Letter Spacing | `letter_spacing` | Material property | ✅ Full control |
| Overlay Bold/Italic | `bold`, `italic` | `bold_width`, `italic_degree` | ✅ Full control |
| Overlay Background Pill | `background`, `background_alpha`, `background_round_radius` | Material properties | ✅ Full control |
| Overlay Animation In/Out | `animated`, `animation_out` | Animation material | ✅ Full control |
| Overlay Position X/Y | `position_x`, `position_y` | Segment transform | ✅ Full control |
| Caption Font/Color/Stroke | `CaptionStyle` fields | `_build_captions` | ✅ Full control |
| Caption Position | `position_y` | Segment transform | ✅ Full control |
| Heading Card Styling | Multiple fields | `_build_headings` | ✅ Full control |
| Title Card Duration | `title_card_duration_ms` | `_build_headings` | ✅ Full control |
| Canvas Background Color | `CanvasStyle` | Canvas material | ✅ Full control |
| Emotional Beat Tagging | `EmotionalBeat` | Planning context | ✅ Full control |
| Editor Brief / Pacing Arc | Root fields | Planning context | ✅ Full control |

### 🔴 CRITICAL BUGS (Must Fix)

| # | Bug | File | Impact |
|---|-----|------|--------|
| 1 | **F-string `{{genre_block}}` and `{{brief}}` double-brace bug** | [capcut_plan.py](file:///e:/Capcut%20Automation/agents/nodes/capcut_plan.py#L475) | LLM has ZERO episode context — plans are generated blind |
| 2 | **Model set to `gemini-3.1-flash-lite`** | [config.py](file:///e:/Capcut%20Automation/config.py#L18) | Lite model cannot produce quality creative decisions |

### 🟡 SIGNIFICANT GAPS (Agent Claims Control But Doesn't Deliver)

| # | Gap | Schema | Builder | Fix |
|---|-----|--------|---------|-----|
| 3 | **SFX type variants all play same sound** | ✅ `sfx_type` field | ❌ No variant paths in config | Add `CAPCUT_SFX_PATH_*` to config.py |
| 4 | **Caption `animated` from LLM ignored** | ✅ `CaptionStyle.animated` | ❌ Uses `config.CAPCUT_CAPTION_ANIM` instead | Honor LLM's decision in builder |
| 5 | **Speed ramping not exposed** | ❌ No schema | ❌ Speed companion unused | Add `ClipSpeed` to schema + builder |

### 🟠 MISSING FEATURES (Not in Schema or Builder)

| # | Feature | CapCut Supports | Prototype Has | Action |
|---|---------|----------------|---------------|--------|
| 6 | Background Music Track | ✅ | ✅ `audios` array | Add BGM schema + builder (separate track) |
| 7 | Cinematic Vignette | ✅ via masks | ✅ `common_mask` | Future: capture mask prototype |
| 8 | Video Effects/Filters/LUTs | ✅ | ✅ `effects`, `video_effects` | Future: capture effect prototypes |
| 9 | Audio Effects (reverb, EQ) | ✅ | ✅ `audio_effects` | Future: capture effect prototypes |
| 10 | Clip Corner Radius | ✅ | ✅ `video_radius` | Future |
| 11 | Color Curves (advanced grading) | ✅ | ✅ `color_curves` | Future |
| 12 | Stickers/Animated Emojis | ✅ | ✅ `stickers` | Future |

---

## Proposed Changes

### Fix 1: Critical F-String Bug
#### [MODIFY] [capcut_plan.py](file:///e:/Capcut%20Automation/agents/nodes/capcut_plan.py)
- Line 475: Change `{{genre_block}}` → `{genre_block}` (single braces)
- Line 511: Change `{{brief}}` → `{brief}` (single braces)
- This single fix will transform the agent from "blind" to "fully contextual"

---

### Fix 2: Upgrade Planner Model
#### [MODIFY] [config.py](file:///e:/Capcut%20Automation/config.py)
- Line 18: Change `gemini-3.1-flash-lite` → `gemini-2.5-pro`
- The Senior Editor prompt is 3000+ tokens with complex creative reasoning — a lite model cannot handle it

---

### Fix 3: SFX Variant Paths + Config
#### [MODIFY] [config.py](file:///e:/Capcut%20Automation/config.py)
- Add `CAPCUT_SFX_PATH_WHOOSH_LARGE`, `CAPCUT_SFX_PATH_WHOOSH_SMALL`, `CAPCUT_SFX_PATH_IMPACT` configuration
- Set defaults to the prototype's SFX path (so existing behavior doesn't break)
- User can later drop in custom SFX files

---

### Fix 4: Honor LLM's Caption Animation Decision
#### [MODIFY] [capcut.py](file:///e:/Capcut%20Automation/core/capcut.py)
- In `_build_captions`: Use `caption_style.get("animated", config.CAPCUT_CAPTION_ANIM)` instead of only the config flag
- The LLM's creative decision should take priority over the static config

---

### Fix 5: Add Clip Speed Control
#### [MODIFY] [edit_plan.py](file:///e:/Capcut%20Automation/agents/schemas/edit_plan.py)
- Add `ClipSpeed` model with `image_number`, `speed` (0.5=half speed, 1.0=normal, 1.5=fast, 2.0=double), and `reasoning`
- Add `clip_speeds: list[ClipSpeed]` to `EditPlan`

#### [MODIFY] [capcut.py](file:///e:/Capcut%20Automation/core/capcut.py)
- Add `_clip_speed_from_plan()` helper
- In `_build_video()`: patch the speed companion material and adjust `source_timerange` for speed changes

#### [MODIFY] [capcut_plan.py](file:///e:/Capcut%20Automation/agents/nodes/capcut_plan.py)
- Add speed ramping rules to the prompt

---

### Fix 6: Enhance Prompt for Maximum Professional Output
#### [MODIFY] [capcut_plan.py](file:///e:/Capcut%20Automation/agents/nodes/capcut_plan.py)
- Add speed ramping section to the prompt
- Add "cinematic rhythm" rules (e.g., vary zoom intensity across the arc)
- Add "overlay collision prevention" rules
- Strengthen the quality gate checklist
- Add professional editing techniques (match cuts, J-cuts conceptually, visual rhyming)

---

### Fix 7: Add Plan Validation in Build Node
#### [MODIFY] [capcut_build.py](file:///e:/Capcut%20Automation/agents/nodes/capcut_build.py)
- Add a `_validate_plan()` function that checks:
  - `len(image_zooms) == len(images)`
  - `len(transitions) == len(images) - 1`
  - `len(emotional_beats) == len(chapters)`
  - Audio fade-in on chapter 01 exists
  - No simultaneous text overlays
- Log warnings for any violations (don't block the build)

---

## Verification Plan

### Automated Tests
1. After fixing the f-string bug, add a temporary `logger.info(prompt[:500])` to verify the brief and genre block are injected
2. Run the agent in `capcut` mode on an existing episode to generate a new plan and verify the JSON output has all expected fields
3. Check the generated `edit_plan.json` for:
   - `len(image_zooms) == N` (one per image)
   - `len(transitions) == N-1`
   - Diverse zoom directions, not all identical
   - Color grades present (15+ entries)
   - Text overlays present (6-12 entries)

### Manual Verification
1. Open the generated CapCut draft and visually verify:
   - Zoom animations play correctly
   - Color grades are visible
   - Text overlays appear at correct times with correct styling
   - Transitions have varying durations
   - SFX play at cuts (when enabled)
