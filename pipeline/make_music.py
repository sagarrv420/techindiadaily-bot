#!/usr/bin/env python3
"""Synthesize original, royalty-free background loops (no downloads, no licences needed).

Usage: python3 make_music.py OUT_DIR   -> OUT_DIR/bed-1.mp3 ... bed-6.mp3 (about 32 s each)
Soft pad chords + bass + light beat, mixed low so it sits under a voiceover.
"""
import os, subprocess, sys, wave
import numpy as np

SR = 44100
NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}


def hz(name, octave):
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octave + 1) - 69) / 12)


def chord(root, quality):
    steps = {"maj": [0, 4, 7, 11], "min": [0, 3, 7, 10]}[quality]
    base = NOTE[root] + 12 * 4
    return [440.0 * 2 ** ((base + s - 69 + 12) / 12) for s in steps]


def env(n, a=0.02, r=0.3):
    e = np.ones(n)
    ai, ri = int(a * SR), int(r * SR)
    e[:ai] = np.linspace(0, 1, ai)
    e[-ri:] *= np.linspace(1, 0, ri)
    return e


def pad(freqs, dur):
    t = np.arange(int(dur * SR)) / SR
    s = sum(np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * 2 * f * t + 0.5) +
            0.15 * np.sin(2 * np.pi * f * 1.003 * t) for f in freqs)
    lfo = 0.85 + 0.15 * np.sin(2 * np.pi * 0.25 * t)
    return s * lfo * env(len(t), 0.4, 0.6) / len(freqs)


def kick(n):
    t = np.arange(n) / SR
    f = 110 * np.exp(-t * 18) + 45
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)


def hat(n, rng):
    t = np.arange(n) / SR
    return rng.standard_normal(n) * np.exp(-t * 60) * 0.25


def track(prog, bpm, seed, bars=16):
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    bar = 4 * beat
    out = np.zeros(int(bars * bar * SR) + SR)
    for b in range(bars):
        root, q = prog[b % len(prog)]
        start = int(b * bar * SR)
        p = pad(chord(root, q), bar)
        out[start:start + len(p)] += 0.5 * p
        bf = hz(root, 2)
        bt = np.arange(int(bar * SR)) / SR
        bass = np.sin(2 * np.pi * bf * bt) * env(len(bt), 0.01, 0.2) * 0.35
        out[start:start + len(bass)] += bass
        if b >= 2:  # beat comes in after 2 bars
            for k in range(4):
                ks = start + int(k * beat * SR)
                kk = kick(int(0.4 * SR)) * (0.55 if k in (0, 2) else 0.3)
                out[ks:ks + len(kk)] += kk
                for h in (0.5,):
                    hs = start + int((k + h) * beat * SR)
                    hh = hat(int(0.08 * SR), rng)
                    out[hs:hs + len(hh)] += hh
    out = out[: int(bars * bar * SR)]
    out *= env(len(out), 1.0, 2.0)
    return out / np.max(np.abs(out)) * 0.8


def save(x, path):
    wav = path[:-4] + ".wav"
    st = np.stack([x, x], 1)
    with wave.open(wav, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype("<i2").tobytes())
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", wav, "-b:a", "160k", path], check=True)
    os.remove(wav)


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    tracks = [
        ([("C", "maj"), ("A", "min"), ("F", "maj"), ("G", "maj")], 100, 1),   # bright, upbeat
        ([("A", "min"), ("F", "maj"), ("C", "maj"), ("G", "maj")], 92, 2),    # news / serious
        ([("D", "min"), ("A#", "maj"), ("F", "maj"), ("C", "maj")], 110, 3),  # tech, driving
        # 3 more beds so a reel's music doesn't repeat every third day (Sagar, 2026-12-08: no repeated content)
        ([("G", "maj"), ("D", "maj"), ("E", "min"), ("C", "maj")], 104, 4),   # warm, positive
        ([("E", "min"), ("C", "maj"), ("G", "maj"), ("D", "maj")], 96, 5),    # calm explainer
        ([("F", "maj"), ("G", "maj"), ("E", "min"), ("A", "min")], 116, 6),   # quick, energetic
    ]
    for i, (prog, bpm, seed) in enumerate(tracks, 1):
        p = os.path.join(out, f"bed-{i}.mp3")
        save(track(prog, bpm, seed), p)
        print("wrote", p)


if __name__ == "__main__":
    main()
