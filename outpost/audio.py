"""Ambient audio."""

from __future__ import annotations

import array
import random
import wave
from pathlib import Path

from ursina import Audio, Entity, clamp, time

from outpost.constants import WHITE_NOISE_WAV


def ensure_white_noise_wav(
    path: Path = WHITE_NOISE_WAV,
    duration: float = 4.0,
    sample_rate: int = 44100,
) -> Path:
    if path.exists() and path.stat().st_size > 2048:
        return path
    n = int(sample_rate * duration)
    rng = random.Random(42)
    amp = 3200
    prev_f = 0.0
    alpha = 0.22
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        chunk = 4096
        written = 0
        while written < n:
            take = min(chunk, n - written)
            out: list[int] = []
            for _ in range(take):
                raw = (rng.randint(-amp, amp) + rng.randint(-amp, amp)) // 2
                prev_f = alpha * raw + (1.0 - alpha) * prev_f
                s = int(max(-30000, min(30000, prev_f)))
                out.append(s)
            buf = array.array("h", out)
            wf.writeframes(buf.tobytes())
            written += take
    return path


class SmoothRandomNoiseBed(Entity):
    """Loops white noise and drifts volume smoothly between min_vol and max_vol."""

    def __init__(
        self,
        wav_path: Path,
        min_vol: float = 0.1,
        max_vol: float = 0.25,
        smoothing: float = 1.35,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.min_vol = min_vol
        self.max_vol = max_vol
        self.smoothing = smoothing
        self._level = (min_vol + max_vol) * 0.5
        self._target = self._level
        self._hold = random.uniform(1.2, 3.0)

        self.sound = Audio(
            str(wav_path),
            volume=self._level,
            loop=True,
            autoplay=True,
            group="ambient",
        )

    def update(self) -> None:
        if not self.sound or not self.sound.clip:
            return
        self._hold -= time.dt
        if self._hold <= 0:
            self._target = random.uniform(self.min_vol, self.max_vol)
            self._hold = random.uniform(2.2, 5.5)
        k = min(1.0, self.smoothing * time.dt)
        self._level += (self._target - self._level) * k
        self.sound.volume = clamp(self._level, self.min_vol, self.max_vol)
