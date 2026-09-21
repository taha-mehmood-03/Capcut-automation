"""Text-anchored image timing for the CapCut builder.

Each image has a ``script`` line (the narration it illustrates). We want an image
on screen from when its line is spoken until the next image's line is spoken.

The narration audio exists only per chapter, and script lines are *paraphrases*
of the chapter text (not exact substrings), so we locate each line by content-word
overlap rather than exact matching:

  1. assign every image to a chapter (overlap, constrained non-decreasing),
  2. find each line's character offset within its chapter (best content-word
     window, monotonic within the chapter),
  3. map (chapter, offset-fraction) -> absolute time using the *measured* chapter
     audio durations, so timing re-syncs at every chapter boundary.

Pure functions, no I/O. All times are microseconds.
"""

import re
import unicodedata
from difflib import SequenceMatcher


# Small stopword set — dropped so matching keys on distinctive content words.
_STOP = set(
    "the a an of to in on and or but is are was were be been it its for with that "
    "this from has have had as at by we you they i he she him her them not no into "
    "within over up out so now then than too very can could would should will".split()
)


def _norm(s):
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"')
    s = s.replace("—", " ").replace("–", " ").replace("-", " ")
    return s


def _words(s):
    """List of (lowercased word, char_offset) over a normalized string."""
    return [(m.group(0).lower(), m.start()) for m in re.finditer(r"[A-Za-z0-9']+", _norm(s))]


def _content(words):
    return [w for w in words if w not in _STOP and len(w) > 2]


def _content_set(text):
    return set(_content([w for w, _ in _words(text)]))


def _speech_weight(script):
    """Relative speaking-time weight for a script line — its word count
    (including stopwords, since 'the'/'a' still take time to say). Used to
    split an interpolated gap between confident anchors proportionally to how
    long each line actually takes to narrate, instead of evenly by item count."""
    return max(1, len(_words(script)))


def assign_chapters(images, chapters):
    """Chapter index for each image (parallel to ``images``), by best OVERALL
    content-word overlap under a non-decreasing constraint (images and
    chapters both run front-to-back).

    Uses dynamic programming rather than a greedy forward scan. A purely
    greedy version ("advance to whichever chapter best matches THIS item,
    never look back") has a fatal failure mode: one spurious early match
    against a later chapter — easy with generic/recurring documentary
    vocabulary, especially against a SHORT chapter whose raw word-overlap
    isn't diluted by length — permanently excludes every earlier chapter from
    every later item too, since the search range only ever moves forward.
    Confirmed in production: a single early misfire collapsed 98 of 101
    images/videos onto one 72-word outro chapter. The DP instead finds the
    non-decreasing chapter sequence that maximizes TOTAL match quality across
    every item at once, so one locally-tempting-but-wrong match gets
    overridden whenever the globally better path scores higher overall.
    """
    n, m = len(images), len(chapters)
    if not n or not m:
        return [0] * n
    chap_sets = [_content_set(c.get("text", "")) for c in chapters]
    img_keys  = [set(_content([w for w, _ in _words(img.get("script", ""))])) for img in images]
    # Normalize by the ITEM's own key count (not raw overlap count) — same
    # convention as locate_offset's confidence score — so a short chapter
    # can't out-rank the true match purely by having a smaller denominator.
    score = [
        [len(img_keys[i] & chap_sets[c]) / max(1, len(img_keys[i])) for c in range(m)]
        for i in range(n)
    ]

    dp = score[0][:]                      # dp[c] = best total score with item 0 at chapter c
    choice = [[0] * m for _ in range(n)]  # choice[i][c] = the chapter item i-1 used to reach dp[i][c]
    for i in range(1, n):
        prefix_max, prefix_arg = dp[0], 0
        new_dp = [0.0] * m
        for c in range(m):
            if dp[c] > prefix_max:
                prefix_max, prefix_arg = dp[c], c
            new_dp[c] = score[i][c] + prefix_max
            choice[i][c] = prefix_arg
        dp = new_dp

    best_c = max(range(m), key=lambda c: dp[c])
    out = [0] * n
    out[n - 1] = best_c
    for i in range(n - 1, 0, -1):
        best_c = choice[i][best_c]
        out[i - 1] = best_c
    return out


def locate_offset(chapter_text, script, start_word):
    """(word_index, char_offset, confidence, match_end_word) of ``script`` within
    ``chapter_text``.

    Slides a window from ``start_word`` and scores by fraction of the line's
    content-word keys present, keeping the search monotonic within a chapter.
    """
    cw = _words(chapter_text)
    keys = _content([w for w, _ in _words(script)])[:6]
    if not keys or not cw:
        return None
    key_set = set(keys)
    span = max(len(keys) + 2, 4)
    best_i, best_sc = -1, 0.0
    for i in range(start_word, len(cw)):
        win = set(w for w, _ in cw[i:i + span])
        sc = len(key_set & win) / len(key_set)
        if sc > best_sc:
            best_sc, best_i = sc, i
        if best_sc == 1.0:
            break
    if best_i < 0:
        return None
    return best_i, cw[best_i][1], best_sc, best_i + span


def script_anchored_timings(chapters, images, chapter_durs_us, min_dur_us=200_000, conf=0.5):
    """Map image number -> (start_us, duration_us) anchored to the narration.

    ``chapter_durs_us`` is the measured audio length of each chapter, in order.
    Returns ``(timings, flagged)`` — ``flagged`` lists image numbers whose
    script line couldn't be confidently located (interpolated instead), same
    contract as anchor_to_word_times. Returns ({}, [...]) if there is nothing
    usable (caller then falls back further, e.g. to a filename grid).

    DIALOGUE_CLIP beats (``is_dialogue_clip=True``) have no narration: the
    character's line is spoken inside the generated video clip, not by TTS.
    They are placed as fixed-duration silent gaps immediately after the
    previous beat ends, rather than being content-matched to narration text.
    """
    if not images or not chapters or not chapter_durs_us:
        return {}, [img.get("number") for img in images]
    n_ch = min(len(chapters), len(chapter_durs_us))

    # absolute time window for each chapter
    starts = []
    t = 0
    for d in chapter_durs_us[:n_ch]:
        starts.append(t)
        t += d
    total = t

    # Separate narration beats from dialogue-gap beats
    narration_images = [img for img in images if not img.get("is_dialogue_clip")]
    chap_of = assign_chapters(narration_images, chapters[:n_ch])

    # per-image absolute start for NARRATION beats; None = low-confidence
    raw_starts_narr = []
    flagged = []
    cursor_word = {}
    for img, ci in zip(narration_images, chap_of):
        ci = min(ci, n_ch - 1)
        text = chapters[ci].get("text", "") or ""
        sw = cursor_word.get(ci, 0)
        loc = locate_offset(text, img.get("script", ""), sw)
        if loc and loc[2] >= conf and len(text) > 0:
            cursor_word[ci] = loc[3]
            frac = loc[1] / len(_norm(text))
            raw_starts_narr.append(starts[ci] + chapter_durs_us[ci] * min(frac, 0.999))
        else:
            raw_starts_narr.append(None)
            flagged.append(img.get("number"))

    weights_narr = [_speech_weight(img.get("script", "")) for img in narration_images]
    starts_narr_us = _interpolate(raw_starts_narr, total, weights_narr)

    for i in range(1, len(starts_narr_us)):
        if starts_narr_us[i] < starts_narr_us[i - 1]:
            starts_narr_us[i] = starts_narr_us[i - 1]

    # Build a lookup: narration beat number -> start_us
    narr_idx = 0
    narr_start_map = {}
    for img in narration_images:
        try:
            narr_start_map[int(img.get("number"))] = starts_narr_us[narr_idx]
        except (TypeError, ValueError):
            pass
        narr_idx += 1

    # Assign timings for ALL beats in document order.
    # DIALOGUE_CLIP gaps are pinned to the end of the previous beat.
    timings = {}
    prev_end_us = 0
    for i, img in enumerate(images):
        try:
            key = int(img.get("number"))
        except (TypeError, ValueError):
            continue

        if img.get("is_dialogue_clip"):
            # Silent gap: starts where the previous beat ended, lasts clip_seconds
            gap_us = max(min_dur_us, int(img.get("clip_seconds", 4.0) * 1_000_000))
            s = prev_end_us
            timings[key] = (s, gap_us)
            prev_end_us = s + gap_us
        else:
            s = int(round(narr_start_map.get(key, prev_end_us)))
            # Determine next narration beat start to compute duration
            nxt_keys = [
                int(im.get("number"))
                for im in images[i + 1:]
                if not im.get("is_dialogue_clip")
            ]
            if nxt_keys and nxt_keys[0] in narr_start_map:
                nxt = int(round(narr_start_map[nxt_keys[0]]))
            else:
                nxt = total
            dur = max(min_dur_us, nxt - s)
            timings[key] = (s, dur)
            prev_end_us = s + dur

    return timings, flagged


def _text_word_times(text_norm_words, trans_words):
    """Assign a real audio time to every word of the chapter *script text* by
    aligning it to the whisper transcript (same speech, different tokenization,
    e.g. "eighteen" vs "18"). Gaps are linearly interpolated. Returns a list of
    start_us parallel to ``text_norm_words`` (or None if nothing to align)."""
    if not text_norm_words or not trans_words:
        return None
    b = [w for w, _ in trans_words]
    sm = SequenceMatcher(None, text_norm_words, b, autojunk=False)
    times = [None] * len(text_norm_words)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                times[i1 + k] = float(trans_words[j1 + k][1])
    if not any(t is not None for t in times):
        return None
    if times[0] is None:
        times[0] = float(trans_words[0][1])
    if times[-1] is None:
        times[-1] = float(trans_words[-1][1])
    i, n = 0, len(times)
    while i < n:
        if times[i] is not None:
            i += 1
            continue
        j = i
        while j < n and times[j] is None:
            j += 1
        lo, hi, gap = times[i - 1], times[j], j - (i - 1)
        for k in range(i, j):
            times[k] = lo + (hi - lo) * (k - (i - 1)) / gap
        i = j
    return times


def anchor_to_word_times(chapters, images, caption_words, chapter_durs_us,
                         min_dur_us=200_000, conf=0.5, total_us=None):
    """Map image number -> (start_us, duration_us) using real audio timing.

    Returns ``(timings, flagged)`` where ``flagged`` is the list of image numbers
    whose script line could not be matched confidently (their timing is estimated
    between neighbours — the user should spot-check just these in CapCut).

    Per chapter (so one bad match can't cascade): assign each image to its chapter,
    give every word of the chapter *script text* a real audio time by aligning it to
    the transcript, then locate each image's ``SCRIPT`` line in that script text
    (best content-word window, monotonic) and take the real time at that word.
    Matching against the script text (the source of the paraphrases) is more
    reliable than matching the paraphrase to the raw transcript.

    DIALOGUE_CLIP beats (``is_dialogue_clip=True``) are silent gaps — the character
    speaks inside the generated video clip, not via TTS.  They are pinned to the
    end of the previous beat rather than content-matched to any narration text.
    """
    if not images or not caption_words or not chapters or not chapter_durs_us:
        return {}, [img.get("number") for img in images]
    n_ch = min(len(chapters), len(chapter_durs_us))

    bounds, t = [], 0
    for d in chapter_durs_us[:n_ch]:
        bounds.append((t, t + d))
        t += d
    total = max(total_us or 0, t, caption_words[-1][2])

    # transcript words grouped into each chapter's audio window (normalized)
    chap_trans = [[] for _ in range(n_ch)]
    for w in caption_words:
        for ci, (a, b) in enumerate(bounds):
            if a <= w[1] < b:
                chap_trans[ci].append((_norm(w[0]).strip(), w[1]))
                break

    # Only assign narration beats to chapters (dialogue gaps have no script)
    narration_images = [img for img in images if not img.get("is_dialogue_clip")]
    chap_of = assign_chapters(narration_images, chapters[:n_ch])

    # per chapter: script-text words + their real times
    prep = {}
    for ci in set(min(c, n_ch - 1) for c in chap_of):
        tw = _words(chapters[ci].get("text", ""))            # (word, char_off)
        tnorm = [_norm(w).strip() for w, _ in tw]
        twt = _text_word_times(tnorm, chap_trans[ci])
        prep[ci] = (tnorm, twt)

    # Build a raw start time for each NARRATION beat
    narr_raw = [None] * len(narration_images)
    flagged = []
    cursor = {}
    narr_iter = enumerate(zip(narration_images, chap_of))
    for idx, (img, ci) in narr_iter:
        ci = min(ci, n_ch - 1)
        tnorm, twt = prep[ci]
        keys = _content([w for w, _ in _words(img.get("script", ""))])[:6]
        located = False
        if keys and tnorm and twt:
            key_set = set(keys)
            span = max(len(keys) + 2, 4)
            best_i, best_sc = -1, 0.0
            for i in range(cursor.get(ci, 0), len(tnorm)):
                sc = len(key_set & set(tnorm[i:i + span])) / len(key_set)
                if sc > best_sc:
                    best_sc, best_i = sc, i
                if best_sc == 1.0:
                    break
            if best_i >= 0 and best_sc >= conf:
                narr_raw[idx] = float(twt[best_i])
                cursor[ci] = best_i + span
                located = True
        if not located:
            flagged.append(img.get("number"))

    weights_narr = [_speech_weight(img.get("script", "")) for img in narration_images]
    narr_starts = _interpolate(narr_raw, total, weights_narr)
    for i in range(1, len(narr_starts)):
        if narr_starts[i] < narr_starts[i - 1]:
            narr_starts[i] = narr_starts[i - 1]

    # Lookup: narration beat number -> start_us
    narr_start_map = {}
    for ni, img in enumerate(narration_images):
        try:
            narr_start_map[int(img.get("number"))] = narr_starts[ni]
        except (TypeError, ValueError):
            pass

    # Assign timings for ALL beats in document order.
    # DIALOGUE_CLIP gaps are pinned to the end of the previous beat.
    timings = {}
    prev_end_us = 0
    for i, img in enumerate(images):
        try:
            key = int(img.get("number"))
        except (TypeError, ValueError):
            continue

        if img.get("is_dialogue_clip"):
            gap_us = max(min_dur_us, int(img.get("clip_seconds", 4.0) * 1_000_000))
            s = prev_end_us
            timings[key] = (s, gap_us)
            prev_end_us = s + gap_us
        else:
            s = int(round(narr_start_map.get(key, prev_end_us)))
            nxt_keys = [
                int(im.get("number"))
                for im in images[i + 1:]
                if not im.get("is_dialogue_clip")
            ]
            if nxt_keys and nxt_keys[0] in narr_start_map:
                nxt = int(round(narr_start_map[nxt_keys[0]]))
            else:
                nxt = total
            dur = max(min_dur_us, nxt - s)
            timings[key] = (s, dur)
            prev_end_us = s + dur

    return timings, flagged


def _interpolate(values, total, weights=None):
    """Replace None entries by interpolation between known neighbours,
    proportional to ``weights`` (defaults to even spacing when omitted).

    ``weights`` should be each item's relative speaking-time weight (see
    ``_speech_weight``) — this makes an interpolated item's resulting DURATION
    reflect how long its own script actually takes to narrate, instead of an
    even split of whatever gap happens to fall between two confident anchors
    (which could otherwise hand a 6-word line the same multi-minute slice as
    its neighbours purely because they landed in the same low-confidence run).
    """
    out = list(values)
    n = len(out)
    weights = list(weights) if weights else [1.0] * n
    # anchor the start so interpolation has a lower bound
    first = next((i for i, v in enumerate(out) if v is not None), None)
    if first is None:
        # nothing located — spread proportionally to weights across the whole timeline
        tw = sum(weights) or n
        result, cum = [], 0.0
        for w in weights:
            result.append(total * cum / tw)
            cum += w
        return result
    if out[0] is None:
        out[0] = 0.0
    # Deliberately do NOT anchor out[-1] to total: these are segment START
    # times, so forcing the last unlocated image to start AT the audio end
    # made it flash for the minimum duration while the previous image
    # stretched over its narration. Trailing Nones are instead interpolated
    # proportionally to weight between the last confident anchor and total
    # (hi = total below), so every trailing image still gets a fair share of
    # the remaining time, sized to how much it actually has to say.
    i = 0
    while i < n:
        if out[i] is not None:
            i += 1
            continue
        j = i
        while j < n and out[j] is None:
            j += 1
        lo = out[i - 1]
        hi = out[j] if j < n else float(total)
        # Distribute [lo, hi] proportionally to speaking-time weight, covering
        # the confident anchor at i-1 through the last flagged item j-1 (mirrors
        # the even-split's span of j-(i-1) equal pieces when weights are uniform).
        run_weights = weights[i - 1:j]
        tw = sum(run_weights) or len(run_weights)
        cum = run_weights[0]
        for k in range(i, j):
            out[k] = lo + (hi - lo) * cum / tw
            cum += weights[k]
        i = j
    return out


# ─────────────────────────────────────────────────────────────────────────────
#  Clip-duration enforcement post-pass
# ─────────────────────────────────────────────────────────────────────────────

def resolve_clip_source_us(item: dict, episode_meta: dict, cfg=None) -> int | None:
    """Return the expected source duration in microseconds for a video clip.

    Priority chain (highest wins):
      1. Per-clip ``clip_seconds`` parsed from CLIP_SECONDS field in the txt.
      2. Episode-level ``flow_video_duration`` from the txt header
         (e.g. ``FLOW_VIDEO_DURATION: 8s``).
      3. ``config.FLOW_VIDEO_DURATION`` from config.py.
      4. Hard fallback: 4 s.

    Returns ``None`` for non-video items (callers must skip them).
    """
    if item.get("media_type") != "video":
        return None

    # 1. Per-clip
    cs = item.get("clip_seconds")
    if cs is not None:
        try:
            return max(1, int(round(float(cs) * 1_000_000)))
        except (TypeError, ValueError):
            pass

    # 2. Episode meta
    ev = episode_meta.get("flow_video_duration") if episode_meta else None
    if ev is not None:
        try:
            import re as _re
            n = float(_re.match(r"[\d.]+", str(ev).strip()).group())
            return max(1, int(round(n * 1_000_000)))
        except (AttributeError, TypeError, ValueError):
            pass

    # 3. config.py
    if cfg is not None:
        cv = getattr(cfg, "FLOW_VIDEO_DURATION", None)
        if cv is not None:
            try:
                import re as _re
                n = float(_re.match(r"[\d.]+", str(cv).strip()).group())
                return max(1, int(round(n * 1_000_000)))
            except (AttributeError, TypeError, ValueError):
                pass

    # 4. Hardcoded fallback
    return 4_000_000


def enforce_clip_durations(images: list[dict], timings: dict,
                           episode_meta: dict | None = None,
                           cfg=None) -> dict:
    """Post-pass: ensure every video clip occupies at least its source duration
    on the timeline.

    When the text-anchor alignment allocates a slot shorter than the clip's
    actual footage (e.g. a fast-narrated 4-word line paired with an 8-second
    clip), this pass stretches the clip's ``duration_us`` to its source length
    and shifts all subsequent item start times forward by the same amount.
    Start times of clips that are already long enough are untouched.

    ``timings``   – {image_number: (start_us, duration_us)} from anchor_to_word_times
    ``images``    – the parsed images list (for media_type + clip_seconds lookups)
    ``episode_meta`` – state[\"meta\"] dict with optional flow_video_duration
    ``cfg``       – the config module (for FLOW_VIDEO_DURATION fallback)

    Returns a new timings dict (original is not mutated).
    """
    if not timings:
        return timings

    episode_meta = episode_meta or {}
    items_by_num = {im["number"]: im for im in images}
    # Work in timeline order (by start_us)
    ordered_keys = sorted(timings.keys(), key=lambda k: timings[k][0])

    new_timings = dict(timings)
    cumulative_shift = 0  # total µs added so far (shifts all subsequent starts)

    for key in ordered_keys:
        s, d = new_timings[key]
        s += cumulative_shift          # absorb any shift from earlier clips
        item = items_by_num.get(key) or items_by_num.get(str(key))
        if item is None:
            new_timings[key] = (s, d)
            continue

        src_us = resolve_clip_source_us(item, episode_meta, cfg)
        if src_us is None or d >= src_us:
            # Not a video clip, or already long enough — just absorb the shift
            new_timings[key] = (s, d)
            continue

        # Clip is shorter than its source footage — stretch it
        extra = src_us - d
        new_timings[key] = (s, src_us)
        cumulative_shift += extra

    return new_timings
