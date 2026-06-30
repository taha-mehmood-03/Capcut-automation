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
from core import transcribe
from core.parser import parse_input_file


_PROTO_PATH = Path(__file__).resolve().parent.parent / "templates" / "capcut" / "prototypes.json"

# 001_0-00-0-07.png  ->  number, startMin, startSec, endMin, endSec, ext
_IMG_RE = re.compile(r"^(\d+)_(\d+)-(\d+)-(\d+)-(\d+)\.(png|jpe?g)$", re.IGNORECASE)

# CapCut shows imported stills with this default media duration in its panel.
_PHOTO_MEDIA_DUR = 5_000_000
# Marker file we drop in folders we generate, so we never clobber a user draft.
_MARKER = ".generated_by_agent"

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


def _parse_images(image_dir):
    """Sorted list of {number, start_us, end_us, path, w, h} from filenames.

    If a prompt number has more than one file on disk (e.g. an old .jpeg plus a
    freshly regenerated .png), keep only the most recently modified one so each
    prompt maps to exactly one image."""
    best = {}  # number -> (mtime, path, start_us, end_us)
    for p in sorted(Path(image_dir).iterdir()):
        m = _IMG_RE.match(p.name)
        if not m:
            continue
        num, s_min, s_sec, e_min, e_sec, _ext = m.groups()
        num = int(num)
        mt = p.stat().st_mtime
        if num in best and mt <= best[num][0]:
            continue
        start = (int(s_min) * 60 + int(s_sec)) * 1_000_000
        end = (int(e_min) * 60 + int(e_sec)) * 1_000_000
        best[num] = (mt, p, start, end)

    items = []
    for num, (_mt, p, start, end) in best.items():
        size = _image_size(p)
        items.append({
            "number": num, "start_us": start, "end_us": end, "path": p,
            "w": size[0] if size else 0, "h": size[1] if size else 0,
        })
    items.sort(key=lambda x: (x["start_us"], x["number"]))
    return items


def _kf(t, v):
    return {
        "id": _uid(), "curveType": "Line", "time_offset": int(t),
        "left_control": {"x": 0.0, "y": 0.0}, "right_control": {"x": 0.0, "y": 0.0},
        "values": [v], "string_value": "", "graphID": "",
    }


def _zoom_keyframes(duration, start_scale, end_scale):
    """Linear scale animation (Ken Burns) across the whole segment, on X and Y."""
    return [
        {"id": _uid(), "material_id": "", "property_type": prop,
         "keyframe_list": [_kf(0, start_scale), _kf(duration, end_scale)]}
        for prop in ("KFTypeScaleX", "KFTypeScaleY")
    ]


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


def _build_video(proto, images, scale, materials, config, timings=None, audio_total=None):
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

        # photo material
        pm = copy.deepcopy(proto["photo_material"])
        pm["id"] = _uid()
        pm["path"] = _fwd(im["path"])
        pm["media_path"] = _fwd(im["path"])
        pm["material_name"] = im["path"].name
        if im["w"] and im["h"]:
            pm["width"], pm["height"] = im["w"], im["h"]
        materials.setdefault("videos", []).append(pm)

        # per-segment companions (+ fade transition on all but the last image)
        refs = _clone_companions(proto["photo_companions"], materials)
        if i < n - 1 and proto.get("transition"):
            tr = copy.deepcopy(proto["transition"])
            tr["id"] = _uid()
            tr["duration"] = config.CAPCUT_FADE_US
            materials.setdefault("transitions", []).append(tr)
            refs.append(tr["id"])

        seg = copy.deepcopy(proto["photo_segment"])
        seg["id"] = _uid()
        seg["material_id"] = pm["id"]
        seg["extra_material_refs"] = refs
        seg["target_timerange"] = {"start": start, "duration": duration}
        seg["source_timerange"] = {"start": 0, "duration": duration}
        seg.setdefault("clip", {})["scale"] = {"x": config.CAPCUT_ZOOM_END, "y": config.CAPCUT_ZOOM_END}
        seg["common_keyframes"] = _zoom_keyframes(duration, config.CAPCUT_ZOOM_START, config.CAPCUT_ZOOM_END)
        seg["keyframe_refs"] = []
        segments.append(seg)

    # Clamp the track to cover the whole narration: first image from 0, last image
    # to the audio end (rebuild their zoom keyframes for the new durations).
    def _recover(seg, start, duration):
        seg["target_timerange"] = {"start": start, "duration": duration}
        seg["source_timerange"] = {"start": 0, "duration": duration}
        seg["common_keyframes"] = _zoom_keyframes(
            duration, config.CAPCUT_ZOOM_START, config.CAPCUT_ZOOM_END)

    if segments and audio_total:
        f = segments[0]["target_timerange"]
        _recover(segments[0], 0, f["start"] + f["duration"])
        ls = segments[-1]["target_timerange"]["start"]
        _recover(segments[-1], ls, max(1, audio_total - ls))
    return segments


def _build_audio(proto, wavs, wav_durs, materials):
    segments = []
    cursor = 0
    for p, dur in zip(wavs, wav_durs):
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

        seg = copy.deepcopy(proto["audio_segment"])
        seg["id"] = _uid()
        seg["material_id"] = am["id"]
        seg["extra_material_refs"] = refs
        seg["target_timerange"] = {"start": cursor, "duration": dur}
        seg["source_timerange"] = {"start": 0, "duration": dur}
        seg["volume"] = 1.0
        seg["last_nonzero_volume"] = 1.0
        seg["common_keyframes"] = []
        seg["keyframe_refs"] = []
        segments.append(seg)
        cursor += dur
    return segments


def _overlaps(a0, a1, windows):
    return any(a0 < w1 and a1 > w0 for (w0, w1) in (windows or []))


def _build_captions(proto, caption_chunks, materials, config, windows=None):
    """Build caption text segments from transcript chunks, reusing CapCut's caption
    styling (font/colour/outline) captured in the prototype. Chunks overlapping a
    heading ``window`` are skipped so the VS card shows alone."""
    style_mat = proto.get("caption_text_material")
    seg_tpl = proto.get("caption_segment")
    if not style_mat or not seg_tpl or not caption_chunks:
        return []
    base_content = json.loads(style_mat.get("content", "{}"))
    base_style = (base_content.get("styles") or [{}])[0]
    segments = []
    for ch in caption_chunks:
        if _overlaps(ch["start_us"], ch["end_us"], windows):
            continue
        text = ch["text"]
        mat = copy.deepcopy(style_mat)
        mat["id"] = _uid()
        content = copy.deepcopy(base_content)
        content["text"] = text
        run = copy.deepcopy(base_style)
        run["range"] = [0, len(text)]
        content["styles"] = [run]
        mat["content"] = json.dumps(content, ensure_ascii=False)
        mat["words"] = ch.get("words") or {}
        materials.setdefault("texts", []).append(mat)

        dur = max(1, ch["end_us"] - ch["start_us"])
        refs = []
        anim_tpl = proto.get("text_in_animation")
        if getattr(config, "CAPCUT_CAPTION_ANIM", False) and anim_tpl:
            anim = copy.deepcopy(anim_tpl)
            anim["id"] = _uid()
            materials.setdefault("material_animations", []).append(anim)
            refs.append(anim["id"])
        seg = copy.deepcopy(seg_tpl)
        seg["id"] = _uid()
        seg["material_id"] = mat["id"]
        seg["extra_material_refs"] = refs
        seg["target_timerange"] = {"start": ch["start_us"], "duration": dur}
        seg["source_timerange"] = {"start": 0, "duration": dur}
        seg["common_keyframes"] = []
        seg["keyframe_refs"] = []
        segments.append(seg)
    return segments


def _section_heading(chapter_name):
    """Heading text for a chapter's card, or None to skip (intro/outro).
    'a_vs_b' -> 'A VS B'; otherwise the section title, e.g.
    'how_snakes_lost_legs' -> 'HOW SNAKES LOST LEGS'."""
    name = (chapter_name or "").strip()
    if not name or name.lower() in ("intro", "outro", "introduction", "conclusion", "ending"):
        return None
    if "_vs_" in name:
        left, right = name.split("_vs_", 1)
        return f"{left.replace('_', ' ')} VS {right.replace('_', ' ')}".upper()
    return name.replace("_", " ").upper()


def _text_card(proto, text, start, dur, font, materials, config, animate=True):
    """Build a centered text 'card' (text material + segment) with an optional
    semi-transparent rounded background and the cached slide-in animation."""
    style_mat = proto["caption_text_material"]
    base_content = json.loads(style_mat.get("content", "{}"))
    mat = copy.deepcopy(style_mat)
    mat["id"] = _uid()
    mat["font_size"] = font
    content = copy.deepcopy(base_content)
    content["text"] = text
    run = copy.deepcopy((content.get("styles") or [{}])[0])
    run["range"] = [0, len(text)]
    run["size"] = font
    content["styles"] = [run]
    mat["content"] = json.dumps(content, ensure_ascii=False)
    mat["words"] = {}
    if getattr(config, "CAPCUT_HEADING_CARD_BG", False):
        mat.update({
            "background_color": "#000000", "background_alpha": 0.6,
            "background_style": 1, "background_round_radius": 0.3,
        })
    materials.setdefault("texts", []).append(mat)

    refs = []
    anim_tpl = proto.get("text_in_animation")
    if animate and anim_tpl:
        anim = copy.deepcopy(anim_tpl)
        anim["id"] = _uid()
        materials.setdefault("material_animations", []).append(anim)
        refs.append(anim["id"])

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


def _build_headings(proto, chapters, wav_durs, materials, config, chapter_anchors=None, video_title=None):
    """Centered animated section cards (one per content chapter) + an optional main
    title card over the first image. Returns (segments, windows) where windows are
    (start_us, end_us) spans during which captions are hidden. Each card is anchored to
    the start of its chapter's first image (``chapter_anchors[idx]=(start,img_dur)``)."""
    if not proto.get("caption_text_material") or not proto.get("caption_segment") or not chapters:
        return [], []
    font = getattr(config, "CAPCUT_HEADING_FONT", 12.0)
    max_dur = getattr(config, "CAPCUT_HEADING_US", 2_800_000)
    segments, windows = [], []

    # optional main title card over the very first image
    if getattr(config, "CAPCUT_TITLE_CARD", False) and video_title:
        first = (chapter_anchors or {}).get(0)
        t_dur = min(max_dur + 800_000, first[1]) if first else max_dur + 800_000
        segments.append(_text_card(proto, video_title.upper(), 0, t_dur, font + 2, materials, config))
        windows.append((0, t_dur))

    cursor = 0
    for i, ch in enumerate(chapters):
        ch_start = cursor
        cursor += wav_durs[i] if i < len(wav_durs) else 0
        text = _section_heading(ch.get("name", ""))
        if not text:
            continue
        anchor = (chapter_anchors or {}).get(i)
        start, dur = (anchor[0], min(max_dur, anchor[1])) if anchor else (ch_start, max_dur)
        segments.append(_text_card(proto, text, start, dur, font, materials, config))
        windows.append((start, start + dur))
    return segments, windows


def _build_sfx(proto, video_segs, materials, config):
    """A whoosh sound effect at every image change (start of each image after the
    first), on its own audio track. Reuses the cached SFX material + audio segment
    template; volume is configurable."""
    sfx = proto.get("sfx_material")
    seg_tpl = proto.get("audio_segment")
    if not sfx or not seg_tpl or len(video_segs) < 2:
        return []
    dur = int(sfx.get("duration", 800_000))
    vol = getattr(config, "CAPCUT_SFX_VOLUME", 0.6)
    segments = []
    for v in video_segs[1:]:
        start = v["target_timerange"]["start"]
        sm = copy.deepcopy(sfx)
        sm["id"] = _uid()
        materials.setdefault("audios", []).append(sm)
        refs = _clone_companions(proto.get("audio_companions", []), materials)
        seg = copy.deepcopy(seg_tpl)
        seg["id"] = _uid()
        seg["material_id"] = sm["id"]
        seg["extra_material_refs"] = refs
        seg["target_timerange"] = {"start": int(start), "duration": dur}
        seg["source_timerange"] = {"start": 0, "duration": dur}
        seg["volume"] = vol
        seg["last_nonzero_volume"] = vol
        seg["common_keyframes"] = []
        seg["keyframe_refs"] = []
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
        e = copy.deepcopy(tpl)
        e.update({
            "id": _uid(), "metetype": "photo", "type": 0,
            "file_Path": _fwd(im["path"]), "extra_info": im["path"].name,
            "width": im["w"], "height": im["h"], "duration": _PHOTO_MEDIA_DUR,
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

def build_project(episode_root, config, logger, name=None, input_path=None):
    """Build a CapCut draft for one episode. Returns the draft folder path.

    When ``input_path`` is given, images are timed to their narration line
    (``SCRIPT``) using the measured chapter audio durations; otherwise (or for any
    image we can't anchor) timing falls back to the filename TIMESTAMP grid.
    """
    # Absolute paths are required — CapCut links media by absolute file path.
    episode_root = Path(episode_root).resolve()
    proto = _load_prototypes()

    images = _parse_images(episode_root / "images")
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
    # Preference for image timing: real speech timing from transcription (best) >
    # proportional script anchoring > filename TIMESTAMP grid (last resort).
    timings, caption_chunks, parsed_imgs, chapters, meta = {}, [], [], [], {}
    if input_path:
        try:
            chapters, parsed_imgs, meta = parse_input_file(input_path)
        except Exception as exc:
            logger.warn(f"Could not parse input ({exc}); using filename grid")

    flagged = []
    want_captions = getattr(config, "CAPCUT_CAPTIONS", False)
    if parsed_imgs and want_captions:
        try:
            words, caption_chunks = transcribe.get_transcript(
                episode_root, wavs, getattr(config, "WHISPER_MODEL", "small.en"), logger)
            timings, flagged = align.anchor_to_word_times(
                chapters, parsed_imgs, words, wav_durs, total_us=audio_total)
        except Exception as exc:
            logger.warn(f"Transcription unavailable ({exc}); falling back to proportional timing")
    if parsed_imgs and not timings:
        timings = align.script_anchored_timings(chapters, parsed_imgs, wav_durs)

    n_anchored = sum(1 for im in images if im["number"] in timings)
    src = ("speech (whisper)" if caption_chunks and n_anchored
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

    video_segs = _build_video(proto, images, scale, materials, config, timings, audio_total)
    audio_segs = _build_audio(proto, wavs, wav_durs, materials)
    draft["tracks"] = [
        _make_track(proto, "video_track", video_segs),
        _make_track(proto, "audio_track", audio_segs),
    ]

    # whoosh SFX on each image change (its own audio track)
    sfx_segs = _build_sfx(proto, video_segs, materials, config) if getattr(config, "CAPCUT_SFX", False) else []
    if sfx_segs:
        draft["tracks"].append(_make_track(proto, "audio_track", sfx_segs))

    # section/title cards
    heading_segs, heading_windows = [], []
    if parsed_imgs and getattr(config, "CAPCUT_SECTION_HEADINGS", False):
        # anchor each card to the start of that chapter's first image
        chapter_anchors = {}
        if timings:
            for img, ci in zip(parsed_imgs, align.assign_chapters(parsed_imgs, chapters)):
                if ci in chapter_anchors:
                    continue
                try:
                    t = timings.get(int(img.get("number")))
                except (TypeError, ValueError):
                    t = None
                if t:
                    chapter_anchors[ci] = t
        heading_segs, heading_windows = _build_headings(
            proto, chapters, wav_durs, materials, config, chapter_anchors,
            video_title=meta.get("video_title") if isinstance(meta, dict) else None)

    caption_segs = _build_captions(proto, caption_chunks, materials, config, heading_windows)
    if caption_segs:
        draft["tracks"].append(_make_track(proto, "text_track", caption_segs))
    if heading_segs:
        draft["tracks"].append(_make_track(proto, "text_track", heading_segs))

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
        "n_cards": len(heading_segs),
        "n_sfx": len(sfx_segs),
        "duration_us": audio_total,
        "video_end_us": video_end,
        "audio_end_us": audio_total,
        "coverage_ok": abs(video_end - audio_total) < 1000,
        "flagged": flagged,
    }
