"""Synthesize a small royalty-free SFX bank (48 kHz mono WAV) for short-form edits.

usage: python sfx.py OUT_DIR
Creates: whoosh.wav, pop.wav, boom.wav, ding.wav, riser.wav, cash.wav
"""
import sys
import wave
from pathlib import Path

import numpy as np

SR = 48000
rng = np.random.default_rng(7)


def t_axis(dur):
    return np.arange(int(SR * dur)) / SR


def lowpass(x, cutoff):
    """One-pole low-pass; cutoff may be a scalar or a per-sample array (Hz)."""
    cutoff = np.broadcast_to(np.asarray(cutoff, dtype=float), x.shape)
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    prev = 0.0
    for i in range(len(x)):
        prev = (1 - a[i]) * x[i] + a[i] * prev
        y[i] = prev
    return y


def highpass(x, cutoff):
    return x - lowpass(x, cutoff)


def norm(x, peak=0.9):
    m = np.max(np.abs(x)) or 1.0
    return x / m * peak


def fade(x, ms_in=2, ms_out=10):
    n_in, n_out = int(SR * ms_in / 1000), int(SR * ms_out / 1000)
    x = x.copy()
    if n_in:
        x[:n_in] *= np.linspace(0, 1, n_in)
    if n_out:
        x[-n_out:] *= np.linspace(1, 0, n_out)
    return x


def whoosh(dur=0.55):
    t = t_axis(dur)
    noise = rng.standard_normal(len(t))
    sweep = 300 + 5000 * np.sin(np.pi * t / dur) ** 2  # cutoff opens then closes
    x = lowpass(noise, sweep)
    x = highpass(x, 150)
    env = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 1.5
    return fade(norm(x * env, 0.8))


def pop(dur=0.09):
    t = t_axis(dur)
    f = 1100 * np.exp(-t * 28) + 380
    phase = 2 * np.pi * np.cumsum(f) / SR
    x = np.sin(phase) * np.exp(-t * 45)
    return fade(norm(x, 0.85), 0, 5)


def boom(dur=1.1):
    t = t_axis(dur)
    f = 95 * np.exp(-t * 3.5) + 38
    phase = 2 * np.pi * np.cumsum(f) / SR
    body = np.sin(phase) * np.exp(-t * 3.2)
    click = lowpass(rng.standard_normal(len(t)), 2500) * np.exp(-t * 60)
    x = body + 0.35 * click
    x = np.tanh(2.2 * x)  # a bit of saturation for punch
    return fade(norm(x, 0.95), 0, 40)


def ding(dur=1.3):
    t = t_axis(dur)
    x = np.zeros_like(t)
    for f, a, d in [(1568, 1.0, 3.0), (3136, 0.45, 4.5), (4704, 0.25, 6.0), (2093, 0.3, 3.5)]:
        x += a * np.sin(2 * np.pi * f * t) * np.exp(-t * d)
    return fade(norm(x, 0.7), 1, 60)


def riser(dur=1.0):
    t = t_axis(dur)
    noise = lowpass(rng.standard_normal(len(t)), 800 + 7000 * (t / dur) ** 2)
    f = 200 + 900 * (t / dur) ** 2
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR)
    env = (t / dur) ** 2.2
    x = (0.7 * noise + 0.3 * tone) * env
    return fade(norm(highpass(x, 120), 0.75), 5, 15)


def cash(dur=0.7):
    """Register-style 'ka-ching': metallic tick + bright bell."""
    t = t_axis(dur)
    tick = highpass(rng.standard_normal(len(t)), 3000) * np.exp(-t * 90)
    bell = np.zeros_like(t)
    start = int(0.06 * SR)
    tb = t[: len(t) - start]
    for f, a, d in [(2637, 1.0, 5.0), (3951, 0.6, 6.0), (5274, 0.35, 8.0)]:
        bell[start:] += a * np.sin(2 * np.pi * f * tb) * np.exp(-tb * d)
    return fade(norm(0.6 * tick + bell, 0.7), 0, 40)


def write(path, x):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "sfx")
    out.mkdir(parents=True, exist_ok=True)
    for name, fn in [("whoosh", whoosh), ("pop", pop), ("boom", boom),
                     ("ding", ding), ("riser", riser), ("cash", cash)]:
        write(out / f"{name}.wav", fn())
        print("wrote", out / f"{name}.wav")
