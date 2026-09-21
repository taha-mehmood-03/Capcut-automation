"""Assemble a CapCut project (draft) from generated images + voice.

Reads an episode's ``images/`` (timing encoded in each filename) and
``voice/*.wav``, then writes a brand-new CapCut draft folder so that opening
CapCut shows a finished timeline:

  * images on a video track, timed across the narration (stretched to fit),
    each with a 100%->130% Ken Burns zoom and a fast fade to the next image;
  * narration WAVs on an audio track, placed back-to-back.

The CapCut draft schema is reproduced by *cloning* prototype fragments captured
from a real CapCut v175 project (``templates/capcut/prototypes.json``) — only
ids, paths, timing and keyframes are swapped — so the output matches the exact
CapCut version installed on this machine. CapCut links the two project files by
file path (not by id), so fresh UUIDs everywhere are safe.

All time values are microseconds.
"""

import copy
import json
import re
import shutil
import struct
import time
import uuid
import wave
from pathlib import Path

from core import align
from core import resource_library
from core import transcribe
from core.parser import parse_input_file


_PROTO_PATH = Path(__file__).resolve().parent.parent / "templates" / "capcut" / "prototypes.json"

# 001_0-00-0-07.png  ->  number, startMin, startSec, endMin, endSec, ext
# (.mp4 = an 8s Flow-generated video clip; trimmed to its narration slot, muted)
# Supports both 2-dash (start only) and 4-dash (start-end) filename formats,
# as well as timestamps with decimal seconds (e.g. 10_0-52.00.png, 1_0-00.00-0-06.00.mp4).
_IMG_RE = re.compile(
    r"^(\d+)_(\d+)[:-](\d+(?:\.\d+)?)(?:-(\d+)[:-](\d+(?:\.\d+)?))?\.(png|jpe?g|mp4)$",
    re.IGNORECASE,
)

# CapCut shows imported stills with this default media duration in its panel.
_PHOTO_MEDIA_DUR = 5_000_000
# Marker file we drop in folders we generate, so we never clobber a user draft.
_MARKER = ".generated_by_agent"
# Below this fade duration, skip the transition material entirely for a true
# instant hard cut — a near-zero-duration crossfade still reads as a flicker/
# double-exposure, not a clean cut.
_HARD_CUT_THRESHOLD_US = 50_000

_JPEG_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


# ─────────────────────────────────────────────────────────────────────────────
#  small helpers
# ─────────────────────────────────────────────────────────────────────────────

def _uid():
    return str(uuid.uuid4()).upper()


def _fwd(path):
    """CapCut stores file paths with forward slashes."""
    return str(path).replace("\\", "/")


def _load_prototypes():
    if not _PROTO_PATH.exists():
        raise RuntimeError(f"CapCut prototype file missing: {_PROTO_PATH}")
    return json.loads(_PROTO_PATH.read_text(encoding="utf-8"))


def _wav_duration_us(path):
    with wave.open(str(path), "rb") as w:
        frames = w.getnframes()
        rate = w.getframerate() or 1
    return int(round(frames / rate * 1_000_000))


def _jpeg_size(data):
    i, n = 2, len(data)
    while i + 1 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        i += 2
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            continue
        if i + 2 > n:
            break
        seglen = struct.unpack(">H", data[i:i + 2])[0]
        if marker in _JPEG_SOF and i + 7 <= n:
            h, w = struct.unpack(">HH", data[i + 3:i + 7])
            return int(w), int(h)
        i += seglen
    return None


def _image_size(path):
    """(width, height) read straight from the PNG/JPEG header, or None."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", data[16:24])
            return int(w), int(h)
        if data[:2] == b"\xff\xd8":
            return _jpeg_size(data)
    except Exception:
        pass
    return None


def _mp4_boxes(data, start, end):
    """Yield (box_type, payload_start, payload_end) for MP4 boxes in data[start:end]."""
    i = start
    while i + 8 <= end:
        size, btype = struct.unpack(">I4s", data[i:i + 8])
        payload = i + 8
        if size == 1 and i + 16 <= end:  # 64-bit largesize
            size = struct.unpack(">Q", data[i + 8:i + 16])[0]
            payload = i + 16
        elif size == 0:                  # box extends to end of file
            size = end - i
        if size < 8 or i + size > end:
            break
        yield btype, payload, i + size
        i += size


def _mp4_info(path):
    """(duration_us, width, height) parsed straight from the MP4 boxes, or None.

    Stdlib-only (struct): moov→mvhd gives duration/timescale (version 0: u32
    timescale at +12 and u32 duration at +16; version 1: u32 timescale at +20,
    u64 duration at +24); moov→trak→tkhd's last 8 bytes are width/height in
    16.16 fixed point (audio traks are 0x0, so take the max across traks)."""
    try:
        data = Path(path).read_bytes()
        dur_us, w, h = None, 0, 0
        for btype, ps, pe in _mp4_boxes(data, 0, len(data)):
            if btype != b"moov":
                continue
            for btype2, ps2, pe2 in _mp4_boxes(data, ps, pe):
                if btype2 == b"mvhd":
                    version = data[ps2]
                    if version == 1:
                        timescale = struct.unpack(">I", data[ps2 + 20:ps2 + 24])[0]
                        duration = struct.unpack(">Q", data[ps2 + 24:ps2 + 32])[0]
                    else:
                        timescale = struct.unpack(">I", data[ps2 + 12:ps2 + 16])[0]
                        duration = struct.unpack(">I", data[ps2 + 16:ps2 + 20])[0]
                    if timescale:
                        dur_us = int(round(duration / timescale * 1_000_000))
                elif btype2 == b"trak":
                    for btype3, ps3, pe3 in _mp4_boxes(data, ps2, pe2):
                        if btype3 == b"tkhd" and pe3 - ps3 >= 8:
                            tw, th = struct.unpack(">II", data[pe3 - 8:pe3])
                            w, h = max(w, tw >> 16), max(h, th >> 16)
        if dur_us:
            return dur_us, w, h
    except Exception:
        pass
    return None


def _parse_images(image_dir, video_fallback_us=4_000_000):
    """Sorted list of {number, start_us, end_us, path, w, h} from filenames.

    If a prompt number has more than one file on disk (e.g. an old .jpeg plus a
    freshly regenerated .png), keep only the most recently modified one so each
    prompt maps to exactly one image."""
    best = {}  # number -> (mtime, path, start_us, end_us)
    for p in sorted(Path(image_dir).iterdir()):
        m = _IMG_RE.match(p.name)
        if not m:
            continue
        g = m.groups()
        num = int(g[0])
        s_min, s_sec = int(g[1]), float(g[2])
        start = int(round((s_min * 60 + s_sec) * 1_000_000))
        
        if g[3] is not None and g[4] is not None:
            e_min, e_sec = int(g[3]), float(g[4])
            end = int(round((e_min * 60 + e_sec) * 1_000_000))
        else:
            end = None
            
        mt = p.stat().st_mtime
        if num in best:
            prev_mt, prev_p, prev_s, prev_e = best[num]
            if mt < prev_mt:
                continue
            if mt == prev_mt and prev_e is not None and end is None:
                continue
        best[num] = (mt, p, start, end)

    # Sort items by start time first to calculate missing end times
    sorted_nums = sorted(best.keys(), key=lambda n: (best[n][2], n))
    
    # Fill in missing end times
    for i, num in enumerate(sorted_nums):
        mt, p, start, end = best[num]
        if end is None:
            if i + 1 < len(sorted_nums):
                next_num = sorted_nums[i + 1]
                end = best[next_num][2]
            else:
                is_video = p.suffix.lower() == ".mp4"
                if is_video:
                    info = _mp4_info(p)
                    dur = info[0] if info else video_fallback_us
                else:
                    dur = 5_000_000
                end = start + dur
            best[num] = (mt, p, start, end)

    items = []
    for num in sorted_nums:
        mt, p, start, end = best[num]
        is_video = p.suffix.lower() == ".mp4"
        if is_video:
            info = _mp4_info(p)
            if info:
                src_dur_us, w, h = info
            else:
                src_dur_us, w, h = video_fallback_us, 0, 0
        else:
            size = _image_size(p)
            src_dur_us = None
            w, h = (size if size else (0, 0))
        items.append({
            "number": num, "start_us": start, "end_us": end, "path": p,
            "w": w, "h": h,
            "media_type": "video" if is_video else "image",
            "src_dur_us": src_dur_us,
        })
    items.sort(key=lambda x: (x["start_us"], x["number"]))
    return items


def _kf(t, v):
    return {
        "id": _uid(), "curveType": "Line", "time_offset": int(t),
        "left_control": {"x": 0.0, "y": 0.0}, "right_control": {"x": 0.0, "y": 0.0},
        "values": [v], "string_value": "", "graphID": "",
    }


def _eased_values(start, end, n=8):
    """Sample a cubic ease-in-out curve (smoothstep: 3t^2 - 2t^3) between
    start and end at n points (inclusive of both ends)."""
    if n < 2:
        return [start, end]
    values = []
    for i in range(n):
        t = i / (n - 1)
        eased_t = t * t * (3 - 2 * t)
        values.append(start + (end - start) * eased_t)
    return values


_MOTION_KEYFRAMES = 24  # default keyframe density; overridden per-build from
                        # config.CAPCUT_MOTION_KEYFRAMES via _motion_keyframes(n=...)


def _eased_keyframe_list(duration, start, end, n=_MOTION_KEYFRAMES):
    """Build a keyframe_list that eases from start to end across [0, duration]
    using up to n linear-segment keyframes ("curveType": "Line" — the only
    curve type this codebase has verified CapCut accepts) sampled along a
    smooth cubic ease-in-out curve. Many short linear segments following an
    eased curve read as smooth ease-in/out motion overall, without needing an
    unverified Bezier keyframe convention. Degrades gracefully to a plain
    2-keyframe linear motion on very short clips (n shrinks so consecutive
    keyframes stay at least ~1ms apart)."""
    duration = max(1, int(duration))
    n = max(2, min(n, duration // 1000 + 1))
    values = _eased_values(start, end, n)
    return [_kf(round(duration * i / (n - 1)), v) for i, v in enumerate(values)]


def _zoom_keyframes(duration, start_scale, end_scale, n=_MOTION_KEYFRAMES):
    """Eased scale animation (Ken Burns) across the whole segment, on X and Y."""
    return [
        {"id": _uid(), "material_id": "", "property_type": prop,
         "keyframe_list": _eased_keyframe_list(duration, start_scale, end_scale, n)}
        for prop in ("KFTypeScaleX", "KFTypeScaleY")
    ]


def _motion_keyframes(duration, start_scale, end_scale,
                     rotation_drift_deg=0.0,
                     pan_x=0.0, pan_y=0.0, n=_MOTION_KEYFRAMES):
    """Full motion keyframe set: eased scale + optional rotation drift +
    optional eased pan.

    CapCut keyframe property types used here:
      KFTypeScaleX/Y   — zoom (Ken Burns)
      KFTypeRotation   — clockwise rotation in degrees
      KFTypePositionX  — horizontal pan (relative units)
      KFTypePositionY  — vertical pan (relative units)

    Scale and pan use an eased multi-keyframe curve for smooth motion (see
    _eased_keyframe_list); `n` sets how many keyframes sample that curve —
    higher = smoother (config.CAPCUT_MOTION_KEYFRAMES). Rotation stays a plain
    2-point linear drift since its amplitude/duration are small enough that
    easing makes no visible difference and it's not worth the extra keyframes.
    """
    kfs = [
        {"id": _uid(), "material_id": "", "property_type": prop,
         "keyframe_list": _eased_keyframe_list(duration, start_scale, end_scale, n)}
        for prop in ("KFTypeScaleX", "KFTypeScaleY")
    ]
    if rotation_drift_deg:
        kfs.append({
            "id": _uid(), "material_id": "", "property_type": "KFTypeRotation",
            "keyframe_list": [_kf(0, 0.0), _kf(duration, float(rotation_drift_deg))],
        })
    if pan_x:
        kfs.append({
            "id": _uid(), "material_id": "", "property_type": "KFTypePositionX",
            "keyframe_list": _eased_keyframe_list(duration, 0.0, float(pan_x), n),
        })
    if pan_y:
        kfs.append({
            "id": _uid(), "material_id": "", "property_type": "KFTypePositionY",
            "keyframe_list": _eased_keyframe_list(duration, 0.0, float(pan_y), n),
        })
    return kfs


def _alpha_keyframes(duration, fade_in_us=0, fade_out_us=0):
    """Alpha keyframes for clip-level fade-in / fade-out.

    Returns a keyframe group for KFTypeAlpha, or None if both fades are 0.
    """
    if not fade_in_us and not fade_out_us:
        return None
    kf_list = []
    if fade_in_us:
        kf_list += [_kf(0, 0.0), _kf(fade_in_us, 1.0)]
    else:
        kf_list.append(_kf(0, 1.0))
    if fade_out_us:
        fade_start = max(fade_in_us, duration - fade_out_us)
        kf_list += [_kf(fade_start, 1.0), _kf(duration, 0.0)]
    else:
        if not kf_list or kf_list[-1]["time_offset"] < duration:
            kf_list.append(_kf(duration, 1.0))
    return {
        "id": _uid(), "material_id": "", "property_type": "KFTypeAlpha",
        "keyframe_list": kf_list,
    }


def _zoom_params_from_plan(image_number, edit_plan, config):
    """Return (z_start, z_end, rotation_drift, pan_x, pan_y) for an image."""
    default_start = getattr(config, "CAPCUT_ZOOM_START", 1.0)
    default_end   = getattr(config, "CAPCUT_ZOOM_END",   1.3)
    if not edit_plan:
        return default_start, default_end, 0.0, 0.0, 0.0
    for z in edit_plan.get("image_zooms", []):
        if z.get("image_number") == image_number:
            s, e = z.get("zoom_start", default_start), z.get("zoom_end", default_end)
            rot  = z.get("rotation_drift_deg", 0.0)
            px   = z.get("pan_x", 0.0)
            py   = z.get("pan_y", 0.0)
            if z.get("direction") == "out":
                return e, s, rot, px, py
            if z.get("direction") == "static":
                mid = (s + e) / 2
                return mid, mid, 0.0, 0.0, 0.0
            return s, e, rot, px, py
    return default_start, default_end, 0.0, 0.0, 0.0


def _color_grade_from_plan(image_number, edit_plan):
    """Return (hue, saturation, lightness) for an image, or None if not graded."""
    if not edit_plan:
        return None
    for g in edit_plan.get("color_grades", []):
        if g.get("image_number") == image_number:
            return g.get("hue", 0), g.get("saturation", 0), g.get("lightness", 0)
    return None


def _clip_motion_from_plan(image_number, edit_plan):
    """Return (fade_in_us, fade_out_us) for an image, or (0, 0)."""
    if not edit_plan:
        return 0, 0
    for m in edit_plan.get("clip_motions", []):
        if m.get("image_number") == image_number:
            return m.get("fade_in_us", 0), m.get("fade_out_us", 0)
    return 0, 0


def _clip_speed_from_plan(image_number, edit_plan):
    """Return the playback speed multiplier for an image (default 1.0 = normal)."""
    if not edit_plan:
        return 1.0
    for s in edit_plan.get("clip_speeds", []):
        if s.get("image_number") == image_number:
            speed = float(s.get("speed", 1.0))
            # Clamp to safe range so we never produce a 0-duration source_timerange
            return max(0.25, min(2.0, speed))
    return 1.0


def _video_effect_from_plan(image_number, edit_plan):
    """Return (category, effect_name) for an image's named video effect/filter/
    color-curve, or None if not requested. category is one of "video_effects",
    "filters", "color_curves" — matching a resource_library.json category."""
    if not edit_plan:
        return None
    for eff in edit_plan.get("video_effects", []):
        if eff.get("image_number") == image_number:
            return eff.get("category", "video_effects"), eff.get("effect_name")
    return None


def _audio_effect_for_chapter(chapter_num_str, edit_plan):
    """Return the named audio effect for a chapter (e.g. "01"), or None."""
    if not edit_plan:
        return None
    for eff in edit_plan.get("audio_effects", []):
        if str(eff.get("chapter_number", "")).zfill(2) == chapter_num_str:
            return eff.get("effect_name")
    return None


def _transition_params_from_plan(after_image_number, edit_plan, config):
    """Return (fade_us, sfx_enabled, sfx_volume, sfx_type, sfx_dur_us, transition_name)
    for the cut after image N. transition_name is None when the plan didn't
    request a specific one (callers fall back to the registry default)."""
    default_fade    = getattr(config, "CAPCUT_FADE_US", 400_000)
    default_vol     = getattr(config, "CAPCUT_SFX_VOLUME", 0.6)
    default_sfx_dur = 800_000
    if not edit_plan:
        return default_fade, True, default_vol, "whoosh_large", default_sfx_dur, None
    for tr in edit_plan.get("transitions", []):
        if tr.get("after_image_number") == after_image_number:
            fade_us  = int(tr.get("fade_duration_ms", default_fade // 1000) * 1000)
            sfx_type = tr.get("sfx_type", "whoosh_large")
            sfx_dur_us = int(tr.get("sfx_duration_ms", 800) * 1000)
            tr_name = tr.get("transition_name") or None
            return fade_us, tr.get("sfx_enabled", True), tr.get("sfx_volume", default_vol), sfx_type, sfx_dur_us, tr_name
    return default_fade, True, default_vol, "whoosh_large", default_sfx_dur, None


# ─────────────────────────────────────────────────────────────────────────────
#  draft assembly
# ─────────────────────────────────────────────────────────────────────────────

def _clone_companions(proto_companions, materials):
    """Deep-copy each companion material with a fresh id; append to the draft's
    material lists; return the ordered list of new ids for extra_material_refs."""
    refs = []
    for comp in proto_companions:
        cm = copy.deepcopy(comp["material"])
        cm["id"] = _uid()
        materials.setdefault(comp["category"], []).append(cm)
        refs.append(cm["id"])
    return refs


def _clone_named_resource(category, name, materials):
    """Look up ``name`` in the resource library within ``category`` (falling
    back to that category's default entry when name is None/not found), clone
    its captured fragment into ``materials``, and return (new_id, fragment).
    Returns (None, None) if the category has no entries at all (nothing
    captured yet for this capability) — callers must handle that gracefully."""
    entry = resource_library.find_resource(category, name) or resource_library.default_resource(category)
    if not entry:
        return None, None
    frag = copy.deepcopy(entry["fragment"])
    frag["id"] = _uid()
    materials.setdefault(entry["category"], []).append(frag)
    return frag["id"], frag


def _refine_video_timings(images, script_by_number, timings, audio_total, flagged_numbers=None):
    """Recompute each VIDEO item's on-screen duration:

    - CONFIDENTLY-matched clips (a real audio start time was located, i.e.
      NOT in ``flagged_numbers``) get their NATIVE source length. We trust a
      confident match's START, but its "duration" is only ever a byproduct of
      wherever the next item's start happens to land — not a real measurement
      of this clip's own length — so distorting the footage's pace to fill
      that gap isn't warranted. _build_video's existing trim/extend logic
      then naturally becomes a no-op for these (duration == native length).
    - INTERPOLATED clips (low alignment confidence — no reliable start either)
      get a direct word-count/speaking-rate estimate instead, bypassing the
      chapter-text location matching that's unreliable for short lines on
      dense/overlapping-vocabulary scripts. _build_video then trims or
      slow-motion-extends these specific clips to fill that estimated slot.

    ``timings`` supplies start order and every other item's own duration;
    only video entries' durations change here, and every later item's start
    is shifted to absorb the difference so the timeline stays contiguous."""
    if not timings:
        return timings
    flagged_numbers = flagged_numbers or set()
    total_words = sum(max(1, len((script_by_number.get(im["number"], "") or "").split()))
                      for im in images)
    if not total_words or not audio_total:
        return timings
    us_per_word = audio_total / total_words

    ordered = sorted(images, key=lambda im: timings.get(im["number"], (0, 0))[0])
    new_timings = dict(timings)
    shift = 0
    for im in ordered:
        num = im["number"]
        if num not in new_timings:
            continue
        s, d = new_timings[num]
        s = max(0, s - shift)
        if im.get("media_type") == "video":
            if num in flagged_numbers:
                words = max(1, len((script_by_number.get(num, "") or "").split()))
                new_d = max(200_000, int(round(words * us_per_word)))
            else:
                new_d = im.get("src_dur_us") or d
            shift += d - new_d
            d = new_d
        new_timings[num] = (s, d)
    return new_timings


def _build_video(proto, images, scale, materials, config, timings=None, audio_total=None, edit_plan=None):
    """Build the video track. ``timings`` maps an image number -> (start_us,
    duration_us) from script anchoring; images absent from it fall back to the
    filename TIMESTAMP scaled to fit the audio. ``audio_total`` clamps the track to
    span the whole narration (first image from 0, last image to the audio end) so no
    voice plays over a blank screen."""
    timings = timings or {}
    segments = []
    n = len(images)
    for i, im in enumerate(images):
        t = timings.get(im["number"])
        if t is not None:
            start, duration = t[0], max(1, t[1])
        else:
            start = round(im["start_us"] * scale)
            duration = max(1, round(im["end_us"] * scale) - start)

        is_video = im.get("media_type") == "video"

        # photo material (for .mp4 clips: same schema, video-typed fields)
        pm = copy.deepcopy(proto["photo_material"])
        pm["id"] = _uid()
        pm["path"] = _fwd(im["path"])
        pm["media_path"] = _fwd(im["path"])
        pm["material_name"] = im["path"].name
        if im["w"] and im["h"]:
            pm["width"], pm["height"] = im["w"], im["h"]
        if is_video:
            pm["type"] = "video"
            pm["duration"] = im["src_dur_us"]
            pm["has_audio"] = True
        materials.setdefault("videos", []).append(pm)

        # per-segment companions (+ fade transition on all but the last image)
        refs = _clone_companions(proto["photo_companions"], materials)
        if i < n - 1:
            fade_us, _, _, _, _, tr_name = _transition_params_from_plan(im["number"], edit_plan, config)
            if fade_us >= _HARD_CUT_THRESHOLD_US:
                tr_id, tr_frag = _clone_named_resource("transitions", tr_name, materials)
                if tr_id:
                    tr_frag["duration"] = fade_us
                    refs.append(tr_id)
                elif proto.get("transition"):
                    # Registry has nothing at all (shouldn't happen — the default
                    # "Slow Fade" ships seeded) — fall back to the raw prototype.
                    tr = copy.deepcopy(proto["transition"])
                    tr["id"] = _uid()
                    tr["duration"] = fade_us
                    materials.setdefault("transitions", []).append(tr)
                    refs.append(tr["id"])
            # else: true hard cut — no transition material at all. A near-zero-
            # duration crossfade still reads as a flicker, not a clean instant cut.

        seg = copy.deepcopy(proto["photo_segment"])
        seg["id"] = _uid()
        seg["material_id"] = pm["id"]
        seg["extra_material_refs"] = refs
        seg["target_timerange"] = {"start": start, "duration": duration}
        if is_video:
            # Real footage, muted (narration/SFX/BGM carry the sound).
            #
            # Clip LONGER than narration slot → trim (play first `duration` µs at 1x).
            #
            # Clip SHORTER than narration slot → mirror-fill (palindrome loop):
            #   Forward (src µs) + Reversed mirror (remaining µs) + Forward + …
            #   e.g. voice=10s, clip=6s  → 6s fwd + 4s rev
            #        voice=15s, clip=6s  → 6s fwd + 6s rev + 3s fwd
            #   Avoids freeze-frames and slow-motion artefacts while keeping
            #   footage feeling natural (reverse reads as intentional, not glitchy).
            seg["volume"] = 0.0
            src = im["src_dur_us"]

            if duration <= src:
                # Clip is long enough — plain trim, one segment
                seg["source_timerange"] = {"start": 0, "duration": duration}
                seg["target_timerange"] = {"start": start, "duration": duration}
                seg["reverse"] = False
                seg.setdefault("clip", {})["scale"] = {"x": 1.0, "y": 1.0}
                seg["common_keyframes"] = []
                seg["keyframe_refs"] = []
                seg["enable_hsl"] = False
                # HSL grade on the forward trim seg
                grade = _color_grade_from_plan(im["number"], edit_plan)
                if grade:
                    hue, sat, lit = grade
                    for companion_id in refs:
                        for hsl_mat in materials.get("hsl", []):
                            if hsl_mat.get("id") == companion_id:
                                hsl_mat["hue"] = hue
                                hsl_mat["saturation"] = sat
                                hsl_mat["lightness"] = lit
                    seg["enable_hsl"] = True
                video_eff = _video_effect_from_plan(im["number"], edit_plan)
                if video_eff:
                    eff_category, eff_name = video_eff
                    eff_id, _ = _clone_named_resource(eff_category, eff_name, materials)
                    if eff_id:
                        refs.append(eff_id)
                        if eff_category == "color_curves":
                            seg["enable_color_curves"] = True
                        elif eff_category == "filters":
                            seg["enable_adjust"] = True
                        else:
                            seg["enable_lut"] = True
                segments.append(seg)
            else:
                # Mirror-fill: forward + reversed chunks until slot is covered
                remaining     = duration
                cursor        = start
                going_forward = True
                first_chunk   = True
                while remaining > 0:
                    chunk = min(remaining, src)
                    if first_chunk:
                        chunk_seg = seg   # re-use the already-constructed segment
                    else:
                        chunk_seg = copy.deepcopy(proto["photo_segment"])
                        chunk_seg["id"]                  = _uid()
                        chunk_seg["material_id"]         = pm["id"]
                        chunk_seg["extra_material_refs"] = []
                        chunk_seg["volume"]              = 0.0
                        chunk_seg["enable_hsl"]          = False

                    chunk_seg["target_timerange"] = {"start": cursor, "duration": chunk}
                    chunk_seg["source_timerange"] = {"start": 0,      "duration": chunk}
                    chunk_seg["reverse"]           = not going_forward
                    chunk_seg.setdefault("clip", {})["scale"] = {"x": 1.0, "y": 1.0}
                    chunk_seg["common_keyframes"] = []
                    chunk_seg["keyframe_refs"]    = []

                    if first_chunk:
                        # Apply HSL grade and video effects only to the first segment
                        grade = _color_grade_from_plan(im["number"], edit_plan)
                        if grade:
                            hue, sat, lit = grade
                            for companion_id in refs:
                                for hsl_mat in materials.get("hsl", []):
                                    if hsl_mat.get("id") == companion_id:
                                        hsl_mat["hue"] = hue
                                        hsl_mat["saturation"] = sat
                                        hsl_mat["lightness"] = lit
                            chunk_seg["enable_hsl"] = True
                        video_eff = _video_effect_from_plan(im["number"], edit_plan)
                        if video_eff:
                            eff_category, eff_name = video_eff
                            eff_id, _ = _clone_named_resource(eff_category, eff_name, materials)
                            if eff_id:
                                refs.append(eff_id)
                                if eff_category == "color_curves":
                                    chunk_seg["enable_color_curves"] = True
                                elif eff_category == "filters":
                                    chunk_seg["enable_adjust"] = True
                                else:
                                    chunk_seg["enable_lut"] = True

                    segments.append(chunk_seg)
                    cursor        += chunk
                    remaining     -= chunk
                    going_forward  = not going_forward
                    first_chunk    = False

            # Skip the old code path below (already handled above)
            continue_to_effects = False
        else:
            continue_to_effects = True

        if continue_to_effects:
            # Apply LLM-chosen playback speed: source_dur = target_dur * speed
            # speed < 1.0 → slow-mo (fewer source frames stretched over more time)
            # speed > 1.0 → fast-forward (more source frames compressed)
            speed = _clip_speed_from_plan(im["number"], edit_plan)
            source_duration = max(1, int(round(duration * speed)))
            seg["source_timerange"] = {"start": 0, "duration": source_duration}

            # -- Ken Burns + rotation drift + pan (stills only) --
            motion_n = getattr(config, "CAPCUT_MOTION_KEYFRAMES", _MOTION_KEYFRAMES)
            z_start, z_end, rot, px, py = _zoom_params_from_plan(im["number"], edit_plan, config)
            seg.setdefault("clip", {})["scale"] = {"x": z_end, "y": z_end}
            kfs = _motion_keyframes(duration, z_start, z_end, rot, px, py, n=motion_n)

            # -- Alpha fade-in / fade-out --
            fi, fo = _clip_motion_from_plan(im["number"], edit_plan)
            alpha_kf = _alpha_keyframes(duration, fi, fo)
            if alpha_kf:
                kfs.append(alpha_kf)
            seg["common_keyframes"] = kfs
            seg["keyframe_refs"] = []

            # -- Per-image HSL color grade --
            grade = _color_grade_from_plan(im["number"], edit_plan)
            if grade:
                hue, sat, lit = grade
                for companion_id in refs:
                    for hsl_mat in materials.get("hsl", []):
                        if hsl_mat.get("id") == companion_id:
                            hsl_mat["hue"] = hue
                            hsl_mat["saturation"] = sat
                            hsl_mat["lightness"] = lit
            seg["enable_hsl"] = bool(grade)

            # -- Per-image named video effect / filter / color curve --
            video_eff = _video_effect_from_plan(im["number"], edit_plan)
            if video_eff:
                eff_category, eff_name = video_eff
                eff_id, _ = _clone_named_resource(eff_category, eff_name, materials)
                if eff_id:
                    refs.append(eff_id)
                    if eff_category == "color_curves":
                        seg["enable_color_curves"] = True
                    elif eff_category == "filters":
                        seg["enable_adjust"] = True
                    else:
                        seg["enable_lut"] = True

            segments.append(seg)

    # Clamp the track to cover the whole narration: first image from 0, last image
    # to the audio end (rebuild their zoom keyframes for the new durations).
    # IMPORTANT: re-read the edit_plan for the boundary images so the Senior Editor's
    # zoom/rotation/pan decisions are honoured even after duration adjustment.
    def _recover(seg, start, duration, im):
        seg["target_timerange"] = {"start": start, "duration": duration}
        if im.get("media_type") == "video":
            # Same rule as above: trim if the slot is shorter than the source,
            # slow-motion-extend if longer; stay muted, no zoom.
            seg["source_timerange"] = {"start": 0,
                                       "duration": min(duration, im["src_dur_us"])}
            kfs = []
        else:
            speed = _clip_speed_from_plan(im["number"], edit_plan)
            source_duration = max(1, int(round(duration * speed)))
            seg["source_timerange"] = {"start": 0, "duration": source_duration}
            z_s, z_e, rot, px, py = _zoom_params_from_plan(im["number"], edit_plan, config)
            kfs = _motion_keyframes(duration, z_s, z_e, rot, px, py,
                                    n=getattr(config, "CAPCUT_MOTION_KEYFRAMES", _MOTION_KEYFRAMES))
        # Re-apply alpha keyframes if present in the original segment
        for existing_kf in seg.get("common_keyframes", []):
            if existing_kf.get("property_type") == "KFTypeAlpha":
                kfs.append(existing_kf)
                break
        seg["common_keyframes"] = kfs

    if segments and audio_total:
        f = segments[0]["target_timerange"]
        _recover(segments[0], 0, f["start"] + f["duration"], images[0])
        ls = segments[-1]["target_timerange"]["start"]
        _recover(segments[-1], ls, max(1, audio_total - ls), images[-1])
    return segments


def _build_overlay_track(proto, overlay_layers, images, scale, materials, config, timings=None):
    """Build a second, overlapping video track for layered compositing —
    parallax depth, picture-in-picture insets, texture overlays, and
    full-duration adjustment layers (see agents/schemas/edit_plan.py::
    OverlayLayerDecision). Reuses the exact same photo material/segment
    prototypes and _motion_keyframes() helper as the base track; each segment
    is timed to match its paired base-track image and given a higher
    render_index so it always composites above the base track (confirmed a
    real per-segment CapCut field, independent of track order)."""
    if not overlay_layers:
        return []
    timings = timings or {}
    images_by_number = {im["number"]: im for im in images}
    texture_path = getattr(config, "CAPCUT_TEXTURE_OVERLAY_PATH", None)
    segments = []

    for idx, layer in enumerate(overlay_layers):
        base_img = images_by_number.get(layer.get("image_number"))
        if not base_img:
            continue  # LLM referenced a nonexistent image number — skip, never crash the build
        if base_img.get("media_type") == "video":
            continue  # video clips play as-is — no parallax/PIP layer derived from them

        t = timings.get(base_img["number"])
        if t is not None:
            start, duration = t[0], max(1, t[1])
        else:
            start = round(base_img["start_us"] * scale)
            duration = max(1, round(base_img["end_us"] * scale) - start)

        role = layer.get("layer_role", "parallax_bg")
        use_texture = bool(role == "texture_overlay" and texture_path and Path(texture_path).exists())
        source_path = Path(texture_path) if use_texture else base_img["path"]

        pm = copy.deepcopy(proto["photo_material"])
        pm["id"] = _uid()
        pm["path"] = _fwd(source_path)
        pm["media_path"] = _fwd(source_path)
        pm["material_name"] = source_path.name
        if not use_texture and base_img.get("w") and base_img.get("h"):
            pm["width"], pm["height"] = base_img["w"], base_img["h"]
        materials.setdefault("videos", []).append(pm)

        refs = _clone_companions(proto["photo_companions"], materials)

        seg = copy.deepcopy(proto["photo_segment"])
        seg["id"] = _uid()
        seg["material_id"] = pm["id"]
        seg["extra_material_refs"] = refs
        seg["target_timerange"] = {"start": start, "duration": duration}
        seg["source_timerange"] = {"start": 0, "duration": duration}
        # Composite above the base track (base-track segments default to render_index 0)
        seg["render_index"] = 100 + idx

        scale_amt = float(layer.get("scale", 1.0))
        opacity   = float(layer.get("opacity", 1.0))
        z_start   = layer.get("zoom_start")
        z_end     = layer.get("zoom_end")
        seg.setdefault("clip", {})
        seg["clip"]["alpha"] = opacity

        if z_start is not None and z_end is not None:
            # Motion-driven layer (parallax depth): keyframes animate pan/zoom,
            # matching the base track's own zoom-keyframe convention.
            seg["clip"]["scale"] = {"x": float(z_end) * scale_amt, "y": float(z_end) * scale_amt}
            seg["common_keyframes"] = _motion_keyframes(
                duration, float(z_start) * scale_amt, float(z_end) * scale_amt,
                float(layer.get("rotation_drift_deg", 0.0)),
                float(layer.get("pan_x", 0.0)), float(layer.get("pan_y", 0.0)),
                n=getattr(config, "CAPCUT_MOTION_KEYFRAMES", _MOTION_KEYFRAMES),
            )
        else:
            # Static placement (PIP / texture overlay / adjustment layer) — no motion.
            seg["clip"]["scale"] = {"x": scale_amt, "y": scale_amt}
            seg["clip"]["transform"] = {
                "x": float(layer.get("position_x", 0.0)),
                "y": float(layer.get("position_y", 0.0)),
            }
            seg["common_keyframes"] = []
        seg["keyframe_refs"] = []

        segments.append(seg)

    return segments


def _build_music(proto, bgm_path, total_duration_us, materials, volume=0.2):
    """Build a background-music track: a single audio segment playing the
    user-supplied BGM file under the narration. Reuses the exact same audio
    material/segment prototypes as narration — CapCut only has 3 track types
    (video/audio/text), so music isn't structurally distinct, just a second
    audio track with its own low, constant volume.

    NOTE: this does not loop a short BGM file to fill a longer episode (that
    would need multiple back-to-back segments, or risks distorting pitch/speed
    if done via a source/target duration mismatch — the same mechanism this
    codebase uses for deliberate clip-speed ramping). If the BGM file is
    shorter than the episode, it simply plays once and the rest of the
    episode has no music; if longer, it's trimmed to the episode length.
    """
    if not bgm_path:
        return []
    bgm_path = Path(bgm_path)
    if not bgm_path.exists():
        return []
    bgm_dur = _wav_duration_us(bgm_path)
    if bgm_dur <= 0:
        return []

    am = copy.deepcopy(proto["audio_material"])
    am["id"] = _uid()
    am["unique_id"] = _uid()
    am["path"] = _fwd(bgm_path)
    am["name"] = bgm_path.name
    am["duration"] = bgm_dur
    for stale in ("music_id", "resource_id", "third_resource_id", "effect_id",
                  "app_id", "text_id", "video_id", "request_id"):
        if stale in am:
            am[stale] = ""
    materials.setdefault("audios", []).append(am)

    refs = _clone_companions(proto["audio_companions"], materials)

    play_dur = max(1, min(bgm_dur, total_duration_us))
    seg = copy.deepcopy(proto["audio_segment"])
    seg["id"] = _uid()
    seg["material_id"] = am["id"]
    seg["extra_material_refs"] = refs
    seg["target_timerange"] = {"start": 0, "duration": play_dur}
    seg["source_timerange"] = {"start": 0, "duration": play_dur}
    seg["volume"] = volume
    seg["last_nonzero_volume"] = volume
    seg["common_keyframes"] = []
    seg["keyframe_refs"] = []
    return [seg]


def _build_audio(proto, wavs, wav_durs, materials, audio_volumes=None, edit_plan=None):
    """Build narration audio segments. audio_volumes = {chapter_num_str: volume}."""
    vol_map = {str(av.get("chapter_number", "")).zfill(2): float(av.get("volume", 1.0))
               for av in (audio_volumes or [])}
    segments = []
    cursor = 0
    for idx, (p, dur) in enumerate(zip(wavs, wav_durs), 1):
        ch_num = str(idx).zfill(2)
        am = copy.deepcopy(proto["audio_material"])
        am["id"] = _uid()
        am["unique_id"] = _uid()
        am["path"] = _fwd(p)
        am["name"] = p.name
        am["duration"] = dur
        for stale in ("music_id", "resource_id", "third_resource_id", "effect_id",
                      "app_id", "text_id", "video_id", "request_id"):
            if stale in am:
                am[stale] = ""
        materials.setdefault("audios", []).append(am)

        refs = _clone_companions(proto["audio_companions"], materials)

        # ── Per-chapter named audio effect (optional) ──────────────────────────
        audio_eff_name = _audio_effect_for_chapter(ch_num, edit_plan)
        if audio_eff_name:
            eff_id, _ = _clone_named_resource("audio_effects", audio_eff_name, materials)
            if eff_id:
                refs.append(eff_id)

        seg = copy.deepcopy(proto["audio_segment"])
        seg["id"] = _uid()
        seg["material_id"] = am["id"]
        seg["extra_material_refs"] = refs
        seg["target_timerange"] = {"start": cursor, "duration": dur}
        seg["source_timerange"] = {"start": 0, "duration": dur}
        vol = vol_map.get(ch_num, 1.0)
        seg["volume"] = vol
        seg["last_nonzero_volume"] = vol
        seg["common_keyframes"] = []
        seg["keyframe_refs"] = []
        segments.append(seg)
        cursor += dur
    return segments


def _overlaps(a0, a1, windows):
    return any(a0 < w1 and a1 > w0 for (w0, w1) in (windows or []))


def _build_captions(proto, caption_chunks, materials, config, windows=None, caption_style=None):
    """Build caption text segments. caption_style applies font/color/position from EditPlan."""
    style_mat = proto.get("caption_text_material")
    seg_tpl = proto.get("caption_segment")
    if not style_mat or not seg_tpl or not caption_chunks:
        return []
    cs = caption_style or {}
    cap_font       = cs.get("font_size", 7.0)
    cap_pos_y      = cs.get("position_y", 0.35)
    cap_color      = cs.get("text_color_hex")
    cap_stroke_col = cs.get("stroke_color_hex", "#000000")
    cap_stroke_w   = cs.get("stroke_width", 0.09)
    cap_shadow     = cs.get("has_shadow", True)
    cap_spacing    = cs.get("letter_spacing", 0.0)
    base_content = json.loads(style_mat.get("content", "{}"))
    base_style = (base_content.get("styles") or [{}])[0]
    segments = []
    for ch in caption_chunks:
        if _overlaps(ch["start_us"], ch["end_us"], windows):
            continue
        text = ch["text"]
        mat = copy.deepcopy(style_mat)
        mat["id"] = _uid()
        mat["font_size"] = cap_font
        mat["has_shadow"] = cap_shadow
        mat["letter_spacing"] = cap_spacing
        content = copy.deepcopy(base_content)
        content["text"] = text
        run = copy.deepcopy(base_style)
        run["range"] = [0, len(text)]
        if cap_color:
            run.setdefault("fill", {}).setdefault("content", {})["render_type"] = "solid"
            run["fill"]["content"]["solid"] = {"color": _hex_to_rgb01(cap_color)}
            run["strokes"] = [{
                "content": {"render_type": "solid",
                             "solid": {"color": _hex_to_rgb01(cap_stroke_col)}},
                "width": cap_stroke_w, "mode": 0,
            }]
        content["styles"] = [run]
        mat["content"] = json.dumps(content, ensure_ascii=False)
        mat["words"] = ch.get("words") or {}
        materials.setdefault("texts", []).append(mat)

        dur = max(1, ch["end_us"] - ch["start_us"])
        refs = []
        # Honor the LLM's animated decision from caption_style; fall back to config flag
        use_anim = cs.get("animated", getattr(config, "CAPCUT_CAPTION_ANIM", False))
        if use_anim:
            anim_id, _ = _clone_named_resource("text_animations_in", cs.get("animation_in_name"), materials)
            if anim_id:
                refs.append(anim_id)
            elif proto.get("text_in_animation"):
                anim = copy.deepcopy(proto["text_in_animation"])
                anim["id"] = _uid()
                materials.setdefault("material_animations", []).append(anim)
                refs.append(anim["id"])
        seg = copy.deepcopy(seg_tpl)
        seg["id"] = _uid()
        seg["material_id"] = mat["id"]
        seg["extra_material_refs"] = refs
        seg["target_timerange"] = {"start": ch["start_us"], "duration": dur}
        seg["source_timerange"] = {"start": 0, "duration": dur}
        seg.setdefault("clip", {}).setdefault("transform", {})["y"] = cap_pos_y
        seg["common_keyframes"] = []
        seg["keyframe_refs"] = []
        segments.append(seg)
    return segments


def _text_card(proto, text, start, dur, font, materials, config,
               animate=True, style_overrides=None):
    """Build a text card with optional full typography styling.

    style_overrides keys (all optional, from OverlayTextStyle / edit_plan):
      text_color_hex, stroke_color_hex, stroke_width, has_shadow,
      shadow_alpha, shadow_distance, letter_spacing, bold, italic,
      animation_out, background (bool), background_alpha, background_round_radius.
    """
    so = style_overrides or {}
    style_mat = proto["caption_text_material"]
    base_content = json.loads(style_mat.get("content", "{}"))
    mat = copy.deepcopy(style_mat)
    mat["id"] = _uid()
    mat["font_size"] = font

    # ── Text content + fill color ─────────────────────────────────────────────
    content = copy.deepcopy(base_content)
    content["text"] = text
    run = copy.deepcopy((content.get("styles") or [{}])[0])
    run["range"] = [0, len(text)]
    run["size"] = font
    color_hex = so.get("text_color_hex", "#FFFFFF")
    run.setdefault("fill", {}).setdefault("content", {})["render_type"] = "solid"
    run["fill"]["content"]["solid"] = {"color": _hex_to_rgb01(color_hex)}

    # ── Stroke ───────────────────────────────────────────────────────────────
    stroke_w = so.get("stroke_width", 0.08)
    if stroke_w:
        stroke_color = _hex_to_rgb01(so.get("stroke_color_hex", "#000000"))
        run["strokes"] = [{
            "content": {"render_type": "solid", "solid": {"color": stroke_color}},
            "width": stroke_w, "mode": 0,
        }]
    else:
        run["strokes"] = []
    content["styles"] = [run]
    mat["content"] = json.dumps(content, ensure_ascii=False)
    mat["words"] = {}

    # ── Shadow ────────────────────────────────────────────────────────────────
    mat["has_shadow"] = so.get("has_shadow", False)
    if mat["has_shadow"]:
        mat["shadow_alpha"] = so.get("shadow_alpha", 0.7)
        mat["shadow_distance"] = so.get("shadow_distance", 0.04)
        mat["shadow_color"] = "#000000"
        mat["shadow_angle"] = -45.0
        mat["shadow_smoothing"] = 0.6

    # ── Typography flags ─────────────────────────────────────────────────────
    mat["letter_spacing"] = so.get("letter_spacing", 0.0)
    if so.get("bold"):
        mat["bold_width"] = 0.08
    if so.get("italic"):
        mat["italic_degree"] = 12

    # ── Background pill ─────────────────────────────────────────────────────
    has_bg = so.get("background", True)
    if has_bg:
        mat.update({
            "background_color":        "#000000",
            "background_alpha":        so.get("background_alpha", 0.65),
            "background_style":        1,
            "background_round_radius": so.get("background_round_radius", 0.3),
        })
    materials.setdefault("texts", []).append(mat)

    # ── Animations ───────────────────────────────────────────────────────────
    refs = []
    if animate:
        anim_id, anim_frag = _clone_named_resource("text_animations_in", so.get("animation_in_name"), materials)
        if anim_id is None and proto.get("text_in_animation"):
            # Registry has nothing at all (shouldn't happen — "Slide To Type"
            # ships seeded) — fall back to the raw prototype.
            anim_frag = copy.deepcopy(proto["text_in_animation"])
            anim_frag["id"] = _uid()
            materials.setdefault("material_animations", []).append(anim_frag)
            anim_id = anim_frag["id"]

        if anim_id and so.get("animation_out") and anim_frag.get("animations"):
            # Prefer a real captured "out" animation if one's been registered;
            # otherwise fall back to relabeling a clone of the "in" animation.
            out_entry = (resource_library.find_resource("text_animations_out", so.get("animation_out_name"))
                         or resource_library.default_resource("text_animations_out"))
            if out_entry and out_entry.get("fragment", {}).get("animations"):
                anim_frag["animations"].append(copy.deepcopy(out_entry["fragment"]["animations"][0]))
            else:
                out_anim = copy.deepcopy(anim_frag["animations"][0])
                out_anim["type"] = "out"
                anim_frag["animations"].append(out_anim)

        if anim_id and anim_frag.get("animations"):
            # Professional timing: 1.5-2.0s reads as intentional; much faster
            # reads as an amateur snap. Applies to every phase (in/out/emphasis).
            anim_dur_us = int(so.get("animation_duration_ms", 1800) * 1000)
            for a in anim_frag["animations"]:
                a["duration"] = anim_dur_us

        if anim_id:
            refs.append(anim_id)

    seg = copy.deepcopy(proto["caption_segment"])
    seg["id"] = _uid()
    seg["material_id"] = mat["id"]
    seg["extra_material_refs"] = refs
    seg["target_timerange"] = {"start": int(start), "duration": int(dur)}
    seg["source_timerange"] = {"start": 0, "duration": int(dur)}
    seg.setdefault("clip", {}).setdefault("transform", {})["y"] = 0.0
    seg["clip"]["transform"]["x"] = 0.0
    seg["common_keyframes"] = []
    seg["keyframe_refs"] = []
    return seg


# SFX variant paths — keyed from config (user must have these in their CapCut cache).
# Falls back gracefully to the prototype whoosh_large if variant path not configured.
_SFX_CONFIG_KEYS = {
    "whoosh_large": "CAPCUT_SFX_PATH_WHOOSH_LARGE",
    "whoosh_small": "CAPCUT_SFX_PATH_WHOOSH_SMALL",
    "impact":       "CAPCUT_SFX_PATH_IMPACT",
}


def _build_sfx(proto, video_segs, materials, config, edit_plan=None, images=None):
    """Whoosh SFX at each image cut. Per-transition enable/volume/type from EditPlan."""
    sfx = proto.get("sfx_material")
    seg_tpl = proto.get("audio_segment")
    if not sfx or not seg_tpl or len(video_segs) < 2:
        return []
    segments = []
    img_nums = [img["number"] for img in (images or [])] if images else []
    for idx, v in enumerate(video_segs[1:], 1):
        after_num = img_nums[idx - 1] if idx - 1 < len(img_nums) else None
        _, sfx_enabled, vol, sfx_type, sfx_dur_us, _ = _transition_params_from_plan(after_num, edit_plan, config)
        if not sfx_enabled or sfx_type == "silence":
            continue
        cut_point = v["target_timerange"]["start"]
        dur = sfx_dur_us  # per-transition duration from edit plan
        peak_frac = float(getattr(config, "CAPCUT_SFX_PEAK_FRACTION", 0.5))
        peak_frac = max(0.0, min(1.0, peak_frac))
        prev_start = video_segs[idx - 1]["target_timerange"]["start"]
        start = max(prev_start, cut_point - int(round(dur * peak_frac)))

        # Prefer a real captured CapCut SFX from the resource registry (category
        # name == sfx_type, e.g. a whoosh/impact captured from a premium CapCut
        # sound library via templates/capcut/extract_resources.py); registry is
        # empty for these categories today, so this is a guaranteed no-op that
        # falls straight through to the existing config-path/prototype behavior.
        sm_id, sm = _clone_named_resource(sfx_type, None, materials)
        if sm_id is None:
            sm = copy.deepcopy(sfx)
            sm["id"] = _uid()
            cfg_key = _SFX_CONFIG_KEYS.get(sfx_type)
            if cfg_key:
                variant_path = getattr(config, cfg_key, None)
                if variant_path:
                    sm["path"] = str(variant_path)
            materials.setdefault("audios", []).append(sm)
            sm_id = sm["id"]
        sm["duration"] = dur

        refs = _clone_companions(proto.get("audio_companions", []), materials)
        seg = copy.deepcopy(seg_tpl)
        seg["id"] = _uid()
        seg["material_id"] = sm_id
        seg["extra_material_refs"] = refs
        seg["target_timerange"] = {"start": int(start), "duration": dur}
        seg["source_timerange"] = {"start": 0, "duration": dur}
        seg["volume"] = vol
        seg["last_nonzero_volume"] = vol
        seg["common_keyframes"] = []
        seg["keyframe_refs"] = []
        segments.append(seg)
    return segments


def _hex_to_rgb01(hex_color: str):
    """Convert #RRGGBB to [R,G,B] 0-1 floats for CapCut content JSON."""
    h = hex_color.lstrip("#")
    if len(h) == 6:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return [r / 255.0, g / 255.0, b / 255.0]
    return [1.0, 1.0, 1.0]  # fallback white


def _build_text_overlays(proto, overlays, materials, config):
    """Custom text overlays from the EditPlan — fully styled (color/stroke/shadow/spacing/position)."""
    if not overlays or not proto.get("caption_text_material") or not proto.get("caption_segment"):
        return []
    segments = []
    for ov in overlays:
        ts = ov.get("text_style") or {}
        seg = _text_card(
            proto,
            text         = ov.get("text", ""),
            start        = ov.get("start_us", 0),
            dur          = ov.get("duration_us", 2_500_000),
            font         = ov.get("font_size", 8.0),
            materials    = materials,
            config       = config,
            animate      = ov.get("animated", True),
            style_overrides = ts,
        )
        pos_y = ov.get("position_y", 0.35)
        pos_x = ov.get("position_x", 0.0)
        seg.setdefault("clip", {}).setdefault("transform", {})["y"] = pos_y
        seg["clip"]["transform"]["x"] = pos_x
        segments.append(seg)
    return segments


def _make_track(proto, key, segments):
    t = copy.deepcopy(proto[key])
    t["id"] = _uid()
    t["segments"] = segments
    return t


def _build_meta(proto, name, draft_dir, images, wavs, wav_durs, total):
    meta = copy.deepcopy(proto["meta_skeleton"])
    now = int(time.time() * 1_000_000)
    meta["draft_id"] = _uid()
    meta["draft_name"] = name
    meta["draft_fold_path"] = _fwd(draft_dir)
    meta["draft_root_path"] = str(draft_dir)
    meta["draft_cover"] = "draft_cover.jpg"
    meta["tm_draft_create"] = now
    meta["tm_draft_modified"] = now
    meta["tm_duration"] = total

    media = []
    tpl = proto["media_entry_tpl"]
    for im in images:
        is_video = im.get("media_type") == "video"
        e = copy.deepcopy(tpl)
        e.update({
            "id": _uid(), "metetype": "video" if is_video else "photo", "type": 0,
            "file_Path": _fwd(im["path"]), "extra_info": im["path"].name,
            "width": im["w"], "height": im["h"],
            "duration": im["src_dur_us"] if is_video else _PHOTO_MEDIA_DUR,
        })
        media.append(e)
    for p, dur in zip(wavs, wav_durs):
        e = copy.deepcopy(tpl)
        e.update({
            "id": _uid(), "metetype": "music", "type": 0,
            "file_Path": _fwd(p), "extra_info": p.name,
            "width": 0, "height": 0, "duration": dur,
        })
        media.append(e)
    for bucket in meta.get("draft_materials", []):
        if bucket.get("type") == 0:
            bucket["value"] = media
    return meta


def _write_aux(proto, draft_dir, timeline_id):
    for fn, text in proto.get("aux", {}).items():
        (draft_dir / fn).write_text(text, encoding="utf-8")
    layout = {
        "dockItems": [{"dockIndex": 0, "ratio": 1,
                       "timelineIds": [timeline_id], "timelineNames": ["Timeline 01"]}],
        "layoutOrientation": 1,
    }
    (draft_dir / "timeline_layout.json").write_text(
        json.dumps(layout, ensure_ascii=False), encoding="utf-8")
    now = int(time.time())
    (draft_dir / "draft_settings").write_text(
        f"[General]\ndraft_create_time={now}\ndraft_last_edit_time={now}\n"
        f"real_edit_seconds=0\nreal_edit_keys=1\n", encoding="utf-8")


# ─────────────────────────────────────────────────────────────────────────────
#  public entry point
# ─────────────────────────────────────────────────────────────────────────────

def build_project(
    episode_root,
    config,
    logger,
    name=None,
    input_path=None,
    edit_plan=None,
    image_timings=None,
    caption_chunks=None,
    chapters=None,
    parsed_images=None,
    meta=None,
    flagged_images=None,
):
    """Build a CapCut draft for one episode. Returns the draft folder path.

    When ``input_path`` is given, images are timed to their narration line
    (``SCRIPT``) using the measured chapter audio durations; otherwise (or for any
    image we can't anchor) timing falls back to the filename TIMESTAMP grid.
    """
    # Absolute paths are required — CapCut links media by absolute file path.
    episode_root = Path(episode_root).resolve()
    proto = _load_prototypes()

    try:
        video_fallback_us = int(
            str(getattr(config, "FLOW_VIDEO_DURATION", "4s")).rstrip("s")) * 1_000_000
    except ValueError:
        video_fallback_us = 4_000_000
    images = _parse_images(episode_root / "images", video_fallback_us=video_fallback_us)
    wavs = sorted((episode_root / "voice").glob("*.wav"), key=lambda p: p.name)
    if not images:
        raise RuntimeError(f"No timed images found in {episode_root / 'images'}")
    if not wavs:
        raise RuntimeError(f"No voice WAVs found in {episode_root / 'voice'}")

    wav_durs = [_wav_duration_us(p) for p in wavs]
    audio_total = sum(wav_durs)
    script_total = max(im["end_us"] for im in images)
    scale = (audio_total / script_total) if script_total else 1.0

    # ── timing + captions ──
    # If the agent nodes already computed timings + captions, use them directly
    # (avoids re-running Whisper here). Fall back to the old in-process path if not.
    flagged = []
    want_captions = getattr(config, "CAPCUT_CAPTIONS", False)

    if image_timings:
        # Pre-computed by align_node — use as-is
        timings = image_timings
        flagged = list(flagged_images or [])
        if caption_chunks is None:
            caption_chunks = []
        # Use caller-supplied chapters/images/meta (from agent graph state)
        chapters_local    = chapters or []
        parsed_imgs_local = parsed_images or []
        _meta_local        = meta or {}
        logger.info("CapCut: using pre-computed timings + captions from agent nodes")
    else:
        # Legacy in-process path (direct call from agent.py CLI or re-run without graph)
        timings, parsed_imgs_local, chapters_local, _meta_local = {}, [], [], {}
        if input_path:
            try:
                chapters_local, parsed_imgs_local, _meta_local = parse_input_file(input_path)
            except Exception as exc:
                logger.warn(f"Could not parse input ({exc}); using filename grid")
        if parsed_imgs_local and want_captions:
            try:
                words, caption_chunks = transcribe.get_transcript(
                    episode_root, wavs,
                    getattr(config, "WHISPER_MODEL", "small.en"), logger)
                timings, flagged = align.anchor_to_word_times(
                    chapters_local, parsed_imgs_local, words, wav_durs,
                    total_us=audio_total)
            except Exception as exc:
                logger.warn(f"Transcription unavailable ({exc}); falling back")
        if parsed_imgs_local and not timings:
            timings, flagged = align.script_anchored_timings(chapters_local, parsed_imgs_local, wav_durs)
        if caption_chunks is None:
            caption_chunks = []

    # Video clips: confidently-matched ones get their native source length
    # (trusted enough not to distort footage pace); interpolated ones get a
    # word-count/speaking-rate estimate instead of align.py's raw gap, which
    # is prone to badly misjudging short video-clip lines on dense,
    # overlapping-vocabulary scripts (see _refine_video_timings). Start order
    # and every other item's duration are untouched; only videos' durations
    # change, with the difference absorbed by shifting every later item's start.
    if not image_timings:
        script_by_number = {}
        for p in parsed_imgs_local:
            try:
                script_by_number[int(p.get("number"))] = p.get("script", "")
            except (TypeError, ValueError):
                continue
        flagged_numbers = set()
        for n in flagged:
            try:
                flagged_numbers.add(int(n))
            except (TypeError, ValueError):
                continue
        timings = _refine_video_timings(images, script_by_number, timings, audio_total, flagged_numbers)

    n_anchored = sum(1 for im in images if im["number"] in timings)
    src = ("speech (whisper)" if (caption_chunks or image_timings) and n_anchored
           else "proportional" if n_anchored else f"filename grid (stretch {scale:.3f})")
    logger.info(
        f"CapCut: {len(images)} images, {len(wavs)} voice clips, "
        f"narration {audio_total/1e6:.1f}s; timing = {src}"
        + (f"; {len(caption_chunks)} captions" if caption_chunks else "")
    )
    if flagged:
        logger.warn(
            f"{len(flagged)} image(s) couldn't be matched to speech (estimated — "
            f"check these in CapCut): {', '.join(str(n) for n in flagged)}"
        )

    # Diagnostic only — does not mutate timings/align.py's output. Flags items whose
    # computed on-screen duration collapsed to (near) the floor, the signature of a
    # duplicate/near-duplicate SCRIPT line colliding with a neighbouring prompt's
    # timestamp (see core/align.py's per-chapter cursor).
    SHORT_DUR_US = 500_000
    if timings:
        by_start = sorted(timings.items(), key=lambda kv: kv[1][0])
        collapsed = [num for i, (num, (_, dur)) in enumerate(by_start)
                     if dur <= SHORT_DUR_US and i < len(by_start) - 1]
        if collapsed:
            logger.warn(
                f"{len(collapsed)} prompt(s) got a very short on-screen duration after "
                f"alignment — likely a duplicate/near-duplicate SCRIPT line collided with "
                f"a neighboring prompt: {', '.join(str(n) for n in collapsed)}. "
                f"Check these numbers in the input txt."
            )

    # ── assemble draft_content.json ──
    draft = copy.deepcopy(proto["draft_skeleton"])
    timeline_id = _uid()
    draft["id"] = timeline_id
    draft["name"] = name or episode_root.name
    draft["duration"] = audio_total
    draft["canvas_config"] = {
        "background": None, "ratio": "original",
        "width": config.CANVAS_W, "height": config.CANVAS_H,
    }
    materials = draft["materials"]

    # ── Canvas background style from edit_plan ───────────────────────────────────
    canvas_style = (edit_plan or {}).get("canvas_style") or {}
    bg_color = canvas_style.get("background_color_hex", "#000000")
    bg_blur  = canvas_style.get("background_blur", 0.0)
    # patch canvas companion materials
    for canvas_mat in materials.get("canvases", []):
        canvas_mat["color"] = bg_color
        canvas_mat["blur"]  = float(bg_blur)

    # Order clips by their actual timeline start (aligned narration slot when
    # available, scaled filename grid otherwise). Video clips (V01… → 900+)
    # and image prompts can carry overlapping TIMESTAMP grids in the input
    # format, so filename order alone is not chronological.
    def _effective_start(im):
        t = timings.get(im["number"])
        return t[0] if t is not None else round(im["start_us"] * scale)
    images.sort(key=_effective_start)

    video_segs = _build_video(proto, images, scale, materials, config, timings, audio_total, edit_plan=edit_plan)
    audio_segs = _build_audio(proto, wavs, wav_durs, materials,
                              audio_volumes=(edit_plan or {}).get("audio_volumes", []),
                              edit_plan=edit_plan)

    # ── Audio fades on narration WAVs from edit_plan ────────────────────────────
    audio_fades_plan = (edit_plan or {}).get("audio_fades", [])
    if audio_fades_plan and audio_segs:
        ch_map = {str(af.get("chapter_number", "")).zfill(2): af for af in audio_fades_plan}
        for i, a_seg in enumerate(audio_segs):
            ch_num = str(i + 1).zfill(2)
            fade_cfg = ch_map.get(ch_num)
            if fade_cfg:
                fi = int(fade_cfg.get("fade_in_ms", 0) * 1000)
                fo = int(fade_cfg.get("fade_out_ms", 0) * 1000)
                if fi or fo:
                    dur = a_seg["target_timerange"]["duration"]
                    a_kf = _alpha_keyframes(dur, fi, fo)
                    if a_kf:
                        a_seg.setdefault("common_keyframes", []).append(a_kf)

    draft["tracks"] = [
        _make_track(proto, "video_track", video_segs),
        _make_track(proto, "audio_track", audio_segs),
    ]

    # whoosh SFX on each image change (its own audio track)
    sfx_segs = _build_sfx(proto, video_segs, materials, config, edit_plan=edit_plan, images=images) if getattr(config, "CAPCUT_SFX", False) else []
    if sfx_segs:
        draft["tracks"].append(_make_track(proto, "audio_track", sfx_segs))

    # Layered compositing: parallax depth, PIP insets, texture overlays, adjustment layers
    overlay_layer_segs = _build_overlay_track(
        proto, (edit_plan or {}).get("overlay_layers", []), images, scale, materials, config, timings=timings
    )
    if overlay_layer_segs:
        draft["tracks"].append(_make_track(proto, "video_track", overlay_layer_segs))

    # Background music (optional second audio track, user-supplied file)
    bgm_path = getattr(config, "CAPCUT_BGM_PATH", None)
    if bgm_path:
        bgm_plan = (edit_plan or {}).get("background_music") or {}
        bgm_volume = bgm_plan.get("volume", 0.2)
        music_segs = _build_music(proto, bgm_path, audio_total, materials, volume=bgm_volume)
        if music_segs:
            draft["tracks"].append(_make_track(proto, "audio_track", music_segs))

    # EditPlan custom text overlays (fact cards, species names, callouts)
    overlay_segs = []
    if edit_plan and edit_plan.get("text_overlays"):
        overlay_segs = _build_text_overlays(proto, edit_plan["text_overlays"], materials, config)
        if overlay_segs:
            draft["tracks"].append(_make_track(proto, "text_track", overlay_segs))

    caption_style = (edit_plan or {}).get("caption_style") or {}
    caption_segs = _build_captions(proto, caption_chunks, materials, config,
                                   caption_style=caption_style)
    if caption_segs:
        draft["tracks"].append(_make_track(proto, "text_track", caption_segs))

    # ── target folder (never clobber a user draft) ──
    # Project name = the episode id (e.g. "ep3"); shown as-is in CapCut's list.
    draft_name = name or episode_root.name
    draft_dir = Path(config.CAPCUT_DRAFT_DIR) / draft_name
    if draft_dir.exists() and not (draft_dir / _MARKER).exists():
        raise RuntimeError(
            f"Refusing to overwrite existing CapCut draft (not generated by us): {draft_dir}"
        )
    if draft_dir.exists():
        shutil.rmtree(draft_dir)
    draft_dir.mkdir(parents=True, exist_ok=True)

    # ── write files ──
    (draft_dir / "draft_content.json").write_text(
        json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    meta = _build_meta(proto, draft_name, draft_dir, images, wavs, wav_durs, audio_total)
    (draft_dir / "draft_meta_info.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    _write_aux(proto, draft_dir, timeline_id)
    try:
        shutil.copyfile(images[0]["path"], draft_dir / "draft_cover.jpg")
    except Exception:
        pass
    (draft_dir / _MARKER).write_text("", encoding="utf-8")

    logger.success(
        f"CapCut draft written: {draft_dir.name}  "
        f"({len(video_segs)} images + {len(audio_segs)} audio, {audio_total/1e6:.1f}s)"
    )

    video_end = max((s["target_timerange"]["start"] + s["target_timerange"]["duration"]
                     for s in video_segs), default=0)
    return {
        "draft_dir": draft_dir,
        "name": draft_dir.name,
        "n_images": len(video_segs),
        "n_audio": len(audio_segs),
        "n_captions": len(caption_segs),
        "n_sfx": len(sfx_segs),
        "duration_us": audio_total,
        "video_end_us": video_end,
        "audio_end_us": audio_total,
        "coverage_ok": abs(video_end - audio_total) < 1000,
        "flagged": flagged,
    }
