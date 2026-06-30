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


def assign_chapters(images, chapters):
    """Chapter index for each image (parallel to ``images``).

    Best content-word overlap, constrained so the chapter index never decreases
    in image order (images and chapters both run front-to-back).
    """
    chap_sets = [_content_set(c.get("text", "")) for c in chapters]
    out = []
    prev = 0
    for img in images:
        keys = set(_content([w for w, _ in _words(img.get("script", ""))]))
        best, best_sc = prev, -1
        for ci in range(prev, len(chapters)):
            sc = len(keys & chap_sets[ci])
            if sc > best_sc:
                best_sc, best = sc, ci
        out.append(best)
        prev = best
    return out


def locate_offset(chapter_text, script, start_word):
    """(word_index, char_offset, confidence) of ``script`` within ``chapter_text``.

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
    return best_i, cw[best_i][1], best_sc


def script_anchored_timings(chapters, images, chapter_durs_us, min_dur_us=200_000, conf=0.5):
    """Map image number -> (start_us, duration_us) anchored to the narration.

    ``chapter_durs_us`` is the measured audio length of each chapter, in order.
    Returns {} if there is nothing usable (caller then falls back).
    """
    if not images or not chapters or not chapter_durs_us:
        return {}
    n_ch = min(len(chapters), len(chapter_durs_us))

    # absolute time window for each chapter
    starts = []
    t = 0
    for d in chapter_durs_us[:n_ch]:
        starts.append(t)
        t += d
    total = t

    chap_of = assign_chapters(images, chapters[:n_ch])

    # per-image absolute start; None where the locate was low-confidence
    raw_starts = []
    cursor_word = {}
    for img, ci in zip(images, chap_of):
        ci = min(ci, n_ch - 1)
        text = chapters[ci].get("text", "") or ""
        sw = cursor_word.get(ci, 0)
        loc = locate_offset(text, img.get("script", ""), sw)
        if loc and loc[2] >= conf and len(text) > 0:
            cursor_word[ci] = loc[0] + 1
            frac = loc[1] / len(_norm(text))
            raw_starts.append(starts[ci] + chapter_durs_us[ci] * min(frac, 0.999))
        else:
            raw_starts.append(None)  # interpolate below

    # interpolate low-confidence anchors between their confident neighbours
    starts_us = _interpolate(raw_starts, total)

    # enforce non-decreasing starts, then derive durations from the next start
    for i in range(1, len(starts_us)):
        if starts_us[i] < starts_us[i - 1]:
            starts_us[i] = starts_us[i - 1]

    timings = {}
    for i, img in enumerate(images):
        try:
            key = int(img.get("number"))
        except (TypeError, ValueError):
            continue
        s = int(round(starts_us[i]))
        nxt = int(round(starts_us[i + 1])) if i + 1 < len(images) else total
        dur = max(min_dur_us, nxt - s)
        timings[key] = (s, dur)
    return timings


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

    chap_of = assign_chapters(images, chapters[:n_ch])

    # per chapter: script-text words + their real times
    prep = {}
    for ci in set(min(c, n_ch - 1) for c in chap_of):
        tw = _words(chapters[ci].get("text", ""))            # (word, char_off)
        tnorm = [_norm(w).strip() for w, _ in tw]
        twt = _text_word_times(tnorm, chap_trans[ci])
        prep[ci] = (tnorm, twt)

    raw, flagged, cursor = [None] * len(images), [], {}
    for idx, (img, ci) in enumerate(zip(images, chap_of)):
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
                raw[idx] = float(twt[best_i])
                cursor[ci] = best_i + 1
                located = True
        if not located:
            flagged.append(img.get("number"))

    starts = _interpolate(raw, total)
    for i in range(1, len(starts)):
        if starts[i] < starts[i - 1]:
            starts[i] = starts[i - 1]

    timings = {}
    for i, img in enumerate(images):
        try:
            key = int(img.get("number"))
        except (TypeError, ValueError):
            continue
        s = int(round(starts[i]))
        nxt = int(round(starts[i + 1])) if i + 1 < len(images) else total
        timings[key] = (s, max(min_dur_us, nxt - s))
    return timings, flagged


def _interpolate(values, total):
    """Replace None entries by linear interpolation between known neighbours."""
    out = list(values)
    n = len(out)
    # anchor the ends so interpolation has bounds
    first = next((i for i, v in enumerate(out) if v is not None), None)
    if first is None:
        # nothing located — spread evenly across the whole timeline
        return [total * i / n for i in range(n)]
    if out[0] is None:
        out[0] = 0.0
    if out[-1] is None:
        out[-1] = float(total)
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
        gap = j - (i - 1)
        for k in range(i, j):
            out[k] = lo + (hi - lo) * (k - (i - 1)) / gap
        i = j
    return out
