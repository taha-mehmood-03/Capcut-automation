"""generate_sfx.py — procedurally synthesize whoosh_small.wav and impact.wav
using only Python's stdlib (wave + math + random). No new pip dependencies.

Why: config.py's CAPCUT_SFX_PATH_WHOOSH_SMALL / CAPCUT_SFX_PATH_IMPACT were both
None, so those two SFX types silently fell back to playing the same captured
"whoosh_large" audio as whoosh_large itself. These files are long enough (with
a silent tail) to cover the maximum sfx_duration_ms the planning prompt ever
requests for each type, since core/capcut.py's _build_sfx() sets the segment's
source_timerange to that requested duration regardless of the underlying
transient's actual length.

v2: reworked DSP for a noticeably less "synthetic" sound — exponential (not
linear) attack/decay envelopes, an exponential/perceptual frequency sweep
instead of a linear one, a low-frequency body layer for physical weight,
basic stereo width (independent L/R noise), and a cheap multi-tap
delay/echo for a sense of space. Still pure stdlib.

Run once (or re-run to regenerate):
    python templates/capcut/sfx/generate_sfx.py

Outputs land next to this script:
    templates/capcut/sfx/whoosh_small.wav
    templates/capcut/sfx/impact.wav
"""
from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 44100
BIT_DEPTH   = 16
OUT_DIR     = Path(__file__).resolve().parent


def _write_wav_stereo(path: Path, left: list[float], right: list[float]) -> None:
    """left/right: floats in [-1.0, 1.0], same length. Clips and writes 16-bit stereo PCM."""
    n = min(len(left), len(right))
    frames = bytearray()
    for i in range(n):
        lv = max(-1.0, min(1.0, left[i]))
        rv = max(-1.0, min(1.0, right[i]))
        frames += struct.pack("<hh", int(lv * 32767), int(rv * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(BIT_DEPTH // 8)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(bytes(frames))


def _normalize(samples: list[float], target_peak: float = 0.9) -> list[float]:
    """Peak-normalize so the loudest sample hits target_peak, avoiding both
    hard-clip distortion and an unnecessarily quiet result."""
    peak = max((abs(s) for s in samples), default=0.0)
    if peak <= 1e-9:
        return samples
    gain = target_peak / peak
    return [s * gain for s in samples]


def _delay_echo(samples: list[float], taps: list[tuple[float, float]]) -> list[float]:
    """Cheap multi-tap delay/echo (a poor man's reverb): sum a few attenuated,
    delayed copies of the signal back into itself. taps: [(delay_seconds, gain), ...]."""
    n = len(samples)
    out = list(samples)
    for delay_s, gain in taps:
        offset = int(delay_s * SAMPLE_RATE)
        for i in range(n - offset):
            out[i + offset] += samples[i] * gain
    return out


def _attack_decay_envelope(t: float, attack_time: float, decay_rate: float) -> float:
    """Exponential attack ease-in, then exponential decay — reads as a real
    recorded transient rather than a mechanical linear ramp."""
    if attack_time > 0 and t < attack_time:
        return 1.0 - math.exp(-6.0 * t / attack_time)
    return math.exp(-decay_rate * max(0.0, t - attack_time))


def _exp_sweep(t: float, duration: float, f_start: float, f_end: float) -> float:
    """Exponential (perceptually-linear pitch) frequency sweep — a plain
    linear Hz sweep reads as artificial; ears perceive pitch logarithmically."""
    frac = min(1.0, max(0.0, t / duration))
    return f_start * ((f_end / f_start) ** frac)


def _filtered_noise(n: int, seed: int, smoothing: float = 0.6) -> list[float]:
    """White noise passed through two cascaded 1-pole low-pass stages for a
    smoother, less harsh/aliased hiss than a single filter stage."""
    rnd = random.Random(seed)
    stage1, stage2 = [], []
    prev = 0.0
    for _ in range(n):
        white = rnd.uniform(-1.0, 1.0)
        prev = smoothing * prev + (1.0 - smoothing) * white
        stage1.append(prev)
    prev = 0.0
    for v in stage1:
        prev = smoothing * prev + (1.0 - smoothing) * v
        stage2.append(prev)
    return stage2


def _whoosh_core(seed: int, duration_s: float = 0.45) -> list[float]:
    """Mono core transient for one whoosh channel: filtered noise + an
    exponential frequency sweep (air/movement) layered with a low-frequency
    body sine (weight) — the low body layer is what a pure sine-sweep/noise
    mix (the old v1 approach) was missing."""
    n = int(SAMPLE_RATE * duration_s)
    noise = _filtered_noise(n, seed=seed, smoothing=0.7)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        env = _attack_decay_envelope(t, attack_time=duration_s * 0.10, decay_rate=5.0)
        freq = _exp_sweep(t, duration_s, 700.0, 2200.0)
        sweep = math.sin(2 * math.pi * freq * t)
        body_freq = 180.0 + 40.0 * math.sin(2 * math.pi * 3.0 * t)  # slow wobble for realism
        body = math.sin(2 * math.pi * body_freq * t)
        sample = (0.45 * noise[i] + 0.35 * sweep + 0.35 * body) * env
        out.append(sample)
    return out


def gen_whoosh_small(total_s: float = 1.2, transient_s: float = 0.45) -> tuple[list[float], list[float]]:
    """Stereo (left, right) whoosh: two independently-seeded noise channels
    sharing the same tonal sweep/body layers (keeps the pitch centered while
    the noise texture gives real stereo width), a cheap echo tap for space,
    peak-normalized. Padded with trailing silence out to total_s so a longer
    requested sfx_duration_ms never reads past the end of the source audio."""
    n_total = int(SAMPLE_RATE * total_s)
    left  = _whoosh_core(seed=42, duration_s=transient_s)
    right = _whoosh_core(seed=43, duration_s=transient_s)
    left  = _delay_echo(left,  [(0.035, 0.22), (0.075, 0.12)])
    right = _delay_echo(right, [(0.045, 0.22), (0.085, 0.12)])  # slightly offset taps widen the stereo image
    left  = _normalize(left,  target_peak=0.75)
    right = _normalize(right, target_peak=0.75)
    left  += [0.0] * (n_total - len(left))
    right += [0.0] * (n_total - len(right))
    return left, right


def _impact_core(seed: int, duration_s: float = 0.35) -> list[float]:
    """Mono core transient for one impact channel: a low thump (fundamental +
    a quiet sub-harmonic for extra weight) plus a sharp noise transient click."""
    n = int(SAMPLE_RATE * duration_s)
    noise = _filtered_noise(n, seed=seed, smoothing=0.35)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        thump_env = _attack_decay_envelope(t, attack_time=0.002, decay_rate=16.0)
        thump = math.sin(2 * math.pi * 95 * t) * thump_env
        sub   = math.sin(2 * math.pi * 48 * t) * thump_env * 0.4  # sub-harmonic for physical weight
        click_env = _attack_decay_envelope(t, attack_time=0.001, decay_rate=140.0)
        transient = noise[i] * click_env
        sample = 0.75 * thump + 0.25 * sub + 0.4 * transient
        out.append(sample)
    return out


def gen_impact(total_s: float = 2.5, transient_s: float = 0.35) -> tuple[list[float], list[float]]:
    """Stereo (left, right) impact: fast-decaying low thump + sub-harmonic +
    noise click, cheap echo tap for a sense of room, peak-normalized. Padded
    with trailing silence out to total_s (see gen_whoosh_small docstring)."""
    n_total = int(SAMPLE_RATE * total_s)
    left  = _impact_core(seed=99, duration_s=transient_s)
    right = _impact_core(seed=100, duration_s=transient_s)
    left  = _delay_echo(left,  [(0.06, 0.18), (0.12, 0.08)])
    right = _delay_echo(right, [(0.07, 0.18), (0.13, 0.08)])
    left  = _normalize(left,  target_peak=0.9)
    right = _normalize(right, target_peak=0.9)
    left  += [0.0] * (n_total - len(left))
    right += [0.0] * (n_total - len(right))
    return left, right


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    wl, wr = gen_whoosh_small()
    _write_wav_stereo(OUT_DIR / "whoosh_small.wav", wl, wr)
    il, ir = gen_impact()
    _write_wav_stereo(OUT_DIR / "impact.wav", il, ir)
    print(f"Wrote {OUT_DIR / 'whoosh_small.wav'}")
    print(f"Wrote {OUT_DIR / 'impact.wav'}")


if __name__ == "__main__":
    main()
