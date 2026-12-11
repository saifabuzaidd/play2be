"""Generate deterministic, low-volume Play2Be ambient loops using only Python's standard library.

Run from any working directory:
    python tools/generate_audio_assets.py
The output is written beside the Godot client assets and is safe to regenerate.
"""
from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 22_050
DURATION_SEC = 18
FADE_SEC = 0.35
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "assets" / "audio"


def _write_loop(path: Path, mode: str, seed: int) -> None:
    frames = SAMPLE_RATE * DURATION_SEC
    rng = random.Random(seed)
    smooth_noise = 0.0
    values = bytearray()
    fade_frames = int(SAMPLE_RATE * FADE_SEC)
    for i in range(frames):
        t = i / SAMPLE_RATE
        raw = rng.uniform(-1.0, 1.0)
        smooth_noise += (raw - smooth_noise) * (0.018 if mode == "air" else 0.055)
        slow = 0.66 + 0.34 * math.sin(2.0 * math.pi * t / 11.0 + 0.7)
        if mode == "air":
            tone = (
                0.11 * math.sin(2.0 * math.pi * 73.4 * t)
                + 0.07 * math.sin(2.0 * math.pi * 109.7 * t + 0.4)
                + 0.035 * math.sin(2.0 * math.pi * 146.8 * t + 1.1)
            )
            sample = (0.20 * smooth_noise + tone) * slow
        else:
            ripple = 0.5 + 0.5 * math.sin(2.0 * math.pi * t / 3.7)
            tone = 0.08 * math.sin(2.0 * math.pi * 196.0 * t + 0.25 * math.sin(2.0 * math.pi * t / 5.3))
            sample = 0.23 * smooth_noise * (0.7 + 0.3 * ripple) + tone
        edge = min(1.0, i / fade_frames, (frames - 1 - i) / fade_frames)
        # A small raised-cosine envelope avoids a click at the loop boundary.
        edge = max(0.0, 0.5 - 0.5 * math.cos(math.pi * edge)) if edge < 1.0 else 1.0
        sample = max(-0.85, min(0.85, sample * edge))
        values.extend(struct.pack("<h", int(sample * 32767)))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(values)


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    assets = (("world_air.wav", "air", 2072), ("river_ambience.wav", "water", 2073))
    for filename, mode, seed in assets:
        path = OUTPUT_DIR / filename
        _write_loop(path, mode, seed)
        print(f"generated {path} ({path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
