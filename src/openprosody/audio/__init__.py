"""WAV ingest and deterministic speech transforms."""

from __future__ import annotations

import io
import math
import wave
from dataclasses import dataclass

import numpy as np
from scipy.io import wavfile


@dataclass(frozen=True)
class Audio:
    samples: np.ndarray
    rate: int
    speaker_ids: tuple[str, ...]
    target_speaker: str

    def __post_init__(self):
        values = np.asarray(self.samples)
        if values.dtype.kind == "i":
            values = values.astype(np.float64) / (1 << (values.dtype.itemsize * 8 - 1))
        elif values.dtype == np.uint8:
            values = (values.astype(np.float64) - 128) / 128
        else:
            values = values.astype(np.float64, copy=False)
        object.__setattr__(self, "samples", values)
        if self.rate <= 0 or self.samples.ndim != 1 or not self.samples.size:
            raise ValueError("Audio must contain mono samples with a positive sample rate")
        if not np.all(np.isfinite(self.samples)) or self.target_speaker not in self.speaker_ids:
            raise ValueError("Invalid sample values or target speaker")


def pcm_to_wav(data: bytes, rate: int = 24_000) -> bytes:
    if not data or len(data) % 2 or rate <= 0:
        raise ValueError("Expected non-empty, 16-bit mono PCM")
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(data)
    return output.getvalue()


def read_wav(data: bytes, speaker_id: str) -> Audio:
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE" or len(data) < 12:
        raise ValueError("Expected a RIFF WAV file")
    if int.from_bytes(data[4:8], "little") + 8 > len(data):
        raise ValueError("Truncated RIFF WAV file")
    rate, values = wavfile.read(io.BytesIO(data))
    if values.dtype.kind == "i":
        samples = values.astype("float64") / (1 << (values.dtype.itemsize * 8 - 1))
    elif values.dtype == np.uint8:
        samples = (values.astype("float64") - 128) / 128
    elif values.dtype.kind == "f":
        samples = values.astype("float64")
    else:
        raise ValueError("Unsupported WAV sample encoding")
    if samples.ndim == 2:
        samples = samples.mean(axis=1)
    return Audio(samples, rate, (speaker_id,), speaker_id)


def pcm16_samples(samples: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(samples * 32768), -32768, 32767).astype("<i2")


def encode_wav(audio: Audio) -> bytes:
    return pcm_to_wav(pcm16_samples(audio.samples).tobytes(), audio.rate)


def rms(samples: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))


def _mix(target: np.ndarray, other: np.ndarray, snr_db: float) -> np.ndarray:
    other_rms, target_rms = rms(other), rms(target)
    if not math.isfinite(snr_db) or not other_rms or not target_rms:
        raise ValueError("SNR requires a finite value and two non-silent signals")
    try:
        scale = target_rms * 10 ** (-snr_db / 20) / other_rms
    except OverflowError:
        raise ValueError("SNR is too large to represent") from None
    mixed = target + other * scale
    peak = float(np.max(np.abs(mixed)))
    if not math.isfinite(peak):
        raise ValueError("SNR produces nonfinite samples")
    return mixed / max(1, peak)


def noise(audio: Audio, snr_db: float, seed: int) -> Audio:
    background = np.random.default_rng(seed).normal(size=audio.samples.size)
    return Audio(_mix(audio.samples, background, snr_db), audio.rate, audio.speaker_ids, audio.target_speaker)


def overlap(target: Audio, other: Audio, snr_db: float) -> Audio:
    if target.rate != other.rate or set(target.speaker_ids) & set(other.speaker_ids):
        raise ValueError("Overlap requires a shared sample rate and distinct speakers")
    length = max(target.samples.size, other.samples.size)
    first = np.pad(target.samples, (0, length - target.samples.size))
    second = np.pad(other.samples, (0, length - other.samples.size))
    return Audio(_mix(first, second, snr_db), target.rate, target.speaker_ids + other.speaker_ids, target.target_speaker)
