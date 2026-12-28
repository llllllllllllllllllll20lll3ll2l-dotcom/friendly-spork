#!/usr/bin/env python3
"""Procedural SFX generator (numpy + wave, no deps beyond numpy).

Builds short 16-bit mono WAVs into assets/sfx/. Run:
    .venv/bin/python tools/make_sfx.py
"""
from __future__ import annotations

import os
import wave

import numpy as np

SR = 22050
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "sfx")

rng = np.random.default_rng(42)


def t(dur: float) -> np.ndarray:
    return np.arange(int(SR * dur)) / SR


def env_exp(sig: np.ndarray, k: float) -> np.ndarray:
    return sig * np.exp(-k * np.linspace(0.0, 1.0, sig.size))


def sine(freq, dur: float, phase: np.ndarray | None = None) -> np.ndarray:
    tt = t(dur)
    if np.isscalar(freq):
        return np.sin(2 * np.pi * freq * tt)
    return np.sin(2 * np.pi * np.cumsum(freq) / SR)


def lowpass(sig: np.ndarray, alpha: float = 0.15) -> np.ndarray:
    out = np.empty_like(sig)
    acc = 0.0
    for i, v in enumerate(sig):
        acc += alpha * (v - acc)
        out[i] = acc
    return out


def save(name: str, sig: np.ndarray, gain: float = 0.8) -> None:
    sig = np.asarray(sig, dtype=float)
    peak = np.max(np.abs(sig)) or 1.0
    data = (sig / peak * gain * 32767).astype(np.int16)
    os.makedirs(OUT, exist_ok=True)
    with wave.open(os.path.join(OUT, f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())
    print(f"sfx {name}.wav  {sig.size / SR:.2f}s")


def square(freq: float, dur: float) -> np.ndarray:
    return np.sign(np.sin(2 * np.pi * freq * t(dur)))


def ui_click() -> None:
    sig = env_exp(square(1150, 0.05), 60.0)
    save("ui_click", sig, 0.5)


def ui_hover() -> None:
    sig = env_exp(sine(880, 0.03), 80.0)
    save("ui_hover", sig, 0.28)


def cash() -> None:
    a = sine(np.linspace(880, 1760, int(SR * 0.30)), 0.30)
    b = sine(np.linspace(1320, 2640, int(SR * 0.30)), 0.30) * 0.4
    sig = env_exp(a + b, 9.0)
    tick = env_exp(lowpass(rng.standard_normal(int(SR * 0.02)), 0.4), 60.0)
    sig[: tick.size] += tick * 0.5
    save("cash", sig, 0.6)


def build() -> None:
    n = int(SR * 0.45)
    thump = env_exp(sine(np.linspace(180, 70, n), 0.45), 14.0)
    clang = env_exp(sine(620, 0.25), 18.0) * 0.5
    clang[: int(SR * 0.20)] += env_exp(sine(930, 0.20), 22.0)[: int(SR * 0.25)] * 0.3
    burst = env_exp(lowpass(rng.standard_normal(int(SR * 0.08)), 0.25), 40.0)
    sig = np.zeros(n)
    sig[: burst.size] += burst * 0.9
    sig[: clang.size] += clang
    sig += thump
    save("build", sig, 0.7)


def pump_loop() -> None:
    """Seamless ~1.2s loop: two low thumps + oil gurgle hiss."""
    dur = 1.2
    n = int(SR * dur)
    sig = np.zeros(n)
    for start in (0.0, 0.6):
        s0 = int(start * SR)
        d = 0.28
        m = int(SR * d)
        f = np.linspace(75, 45, m)
        th = sine(f, d) * np.exp(-16.0 * np.linspace(0, 1, m))
        end = min(n, s0 + m)
        sig[s0:end] += th[: end - s0]
    gurgle = lowpass(rng.standard_normal(n), 0.08)
    wobble = 0.5 + 0.5 * np.sin(2 * np.pi * 2.5 * t(dur))
    sig += gurgle * 0.55 * wobble
    save("pump_loop", sig, 0.55)


def oil_pop() -> None:
    d = 0.13
    f = np.linspace(420, 170, int(SR * d))
    vib = 1.0 + 0.06 * np.sin(2 * np.pi * 55 * t(d))
    sig = env_exp(sine(f * vib, d), 22.0)
    tick = env_exp(lowpass(rng.standard_normal(int(SR * 0.01)), 0.5), 80.0)
    sig[: tick.size] += tick * 0.6
    save("oil_pop", sig, 0.55)


def drill_loop() -> None:
    """Seamless 0.8s loop: grinding rock noise + low motor saw."""
    d = 0.8
    n = int(SR * d)
    noise = rng.standard_normal(n)
    grind = noise - lowpass(noise, 0.35)  # bandpass-ish
    saw_f = 92.0
    saw = 2.0 * ((np.arange(n) * saw_f / SR) % 1.0) - 1.0
    trem = 1.0 + 0.35 * np.sin(2 * np.pi * 12.5 * t(d))
    sig = grind * 0.5 * trem + saw * 0.30
    save("drill_loop", sig, 0.5)


def error() -> None:
    d = 0.11
    a = env_exp(square(150, d), 20.0)
    gap = np.zeros(int(SR * 0.05))
    sig = np.concatenate([a, gap, a])
    save("error", sig, 0.5)


def upgrade() -> None:
    notes = [523.25, 659.25, 783.99, 1046.5]
    parts = []
    for f in notes:
        d = 0.09
        sig = sine(f, d) + 0.35 * sine(f * 2, d)
        parts.append(env_exp(sig, 12.0))
    save("upgrade", np.concatenate(parts), 0.5)


def main() -> None:
    ui_click()
    ui_hover()
    cash()
    build()
    pump_loop()
    oil_pop()
    drill_loop()
    error()
    upgrade()


if __name__ == "__main__":
    main()
