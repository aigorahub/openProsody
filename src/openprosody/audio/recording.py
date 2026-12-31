"""Reproduce a room, microphone and recording channel from dry stems."""

from __future__ import annotations

from dataclasses import dataclass
from math import gcd
from pathlib import Path
import json

import numpy as np
from scipy.signal import butter, fftconvolve, lfilter, resample_poly, sosfilt

from ..cache import Cache, canonical_bytes, digest
from . import Audio, encode_wav, pcm16_samples, read_wav, rms


RATE = 24_000
REVISION = "recording-3"
STAGES = (
    "propagation", "room_noise", "capsule_eq", "electrical_noise", "preamp",
    "saturation", "channel", "dropouts",
)
BASE = {
    "rt60_s": 0.0, "room_mix": 0.12, "distance_m": 1.0,
    "ambient": "pink", "ambient_snr_db": None, "babble_snr_db": None,
    "hvac_db": None, "impulse_db": None, "impulse_count": 0,
    "mic_hz": [50, 10_000], "self_noise_dbfs": None, "hum_dbfs": None, "hum_hz": 60,
    "preamp_db": 0.0, "agc": False, "clip": "hard",
    "telephone": False, "bits": None, "mu_law": False, "dither": False,
    "dropout_probability": 0.0, "dropout_continue": 0.65, "dropout_fill": "zero",
}
PROFILES = {
    "studio": {},
    "laptop_kitchen": {
        "rt60_s": 0.36, "distance_m": 1.6, "ambient_snr_db": 22, "hvac_db": -28,
        "impulse_db": -12, "impulse_count": 3, "mic_hz": [150, 6900],
        "self_noise_dbfs": -51, "hum_dbfs": -56, "preamp_db": 7, "clip": "soft",
    },
    "phone_call": {
        "rt60_s": 0.16, "ambient_snr_db": 23, "mic_hz": [160, 5400],
        "self_noise_dbfs": -54, "agc": True, "telephone": True, "bits": 8,
        "mu_law": True, "dropout_probability": 0.02, "dropout_fill": "hold",
    },
    "focus_group_table": {
        "rt60_s": 0.48, "distance_m": 1.5, "ambient_snr_db": 20, "hvac_db": -28,
        "babble_snr_db": 25, "impulse_db": -9, "impulse_count": 3,
        "mic_hz": [95, 7600], "self_noise_dbfs": -57,
    },
}


@dataclass(frozen=True)
class Stem:
    audio: Audio
    start: int = 0
    distance_m: float | None = None
    source_sha256: str | None = None

    def __post_init__(self):
        if type(self.start) is not int or self.start < 0:
            raise ValueError("Stem start must be a non-negative sample index")


def load_stem(record: dict) -> Stem:
    data = Path(record["path"]).read_bytes()
    if digest(data) != record["sha256"]:
        raise ValueError("Local recording asset changed after confirmation")
    return Stem(read_wav(data, record["speaker_id"]), RATE * record.get("start_ms", 0) // 1000,
                source_sha256=record["sha256"])


def resolve_recording(spec: str | dict) -> dict:
    if isinstance(spec, str):
        spec = {"preset": spec}
    if not isinstance(spec, dict) or set(spec) - {"preset", "intensity", "dsp"}:
        raise ValueError("Recording needs a preset, optional intensity, and optional DSP overrides")
    name, intensity = spec.get("preset", "studio"), spec.get("intensity", "medium")
    if name not in PROFILES or intensity not in ("light", "medium", "heavy"):
        raise ValueError("Unknown recording preset or intensity")
    overrides = spec.get("dsp", {})
    if not isinstance(overrides, dict) or set(overrides) - BASE.keys():
        raise ValueError("Unknown recording DSP setting")
    config = BASE | PROFILES[name]
    change = {"light": -1, "medium": 0, "heavy": 1}[intensity]
    if name != "studio":
        for level in ("ambient_snr_db", "babble_snr_db"):
            if config[level] is not None:
                config[level] -= 6 * change
        for level in ("hvac_db", "impulse_db", "self_noise_dbfs"):
            if config[level] is not None:
                config[level] += 4 * change
        config["rt60_s"] *= 1 + change * 0.35
        config["dropout_probability"] *= 1 + change * 0.5
    config |= overrides
    for key, baseline in BASE.items():
        value = config[key]
        if isinstance(baseline, bool):
            if type(value) is not bool:
                raise ValueError(f"{key} must be a boolean")
        elif isinstance(baseline, list):
            if not isinstance(value, list) or len(value) != 2 or not all(
                type(v) in (int, float) and np.isfinite(v) for v in value
            ) or not 0 < value[0] < value[1] < RATE / 2:
                raise ValueError("mic_hz needs two ordered frequencies below Nyquist")
        elif key == "bits" or isinstance(baseline, int):
            if value is None and key == "bits":
                continue
            if type(value) is not int:
                raise ValueError(f"{key} must be an integer")
        elif not isinstance(baseline, str) and value is not None:
            if type(value) not in (int, float) or not np.isfinite(value):
                raise ValueError(f"{key} must be finite")
    if (config["ambient"] not in ("pink", "brown") or config["clip"] not in ("hard", "soft")
        or config["dropout_fill"] not in ("zero", "hold") or config["hum_hz"] not in (50, 60)
        or config["rt60_s"] < 0 or config["room_mix"] < 0 or config["distance_m"] <= 0
        or config["impulse_count"] < 0
        or not 0 <= config["dropout_probability"] <= 1
        or not 0 <= config["dropout_continue"] <= 1
        or config["bits"] is not None and not 2 <= config["bits"] <= 24):
        raise ValueError("Invalid recording DSP setting")
    return config | {"preset": name, "intensity": intensity}


def resample(samples: np.ndarray, rate: int, to_rate: int = RATE) -> np.ndarray:
    if rate == to_rate:
        return samples
    factor = gcd(rate, to_rate)
    return resample_poly(samples, to_rate // factor, rate // factor)


def stage_rng(seed: int, stage: str) -> np.random.Generator:
    value = int(digest(canonical_bytes([seed, stage]))[:16], 16)
    return np.random.default_rng(value)


def _room_impulse(config: dict, seed: int, speaker: str) -> np.ndarray:
    seconds = config["rt60_s"]
    if not seconds:
        return np.ones(1)
    length = max(1, round(seconds * RATE))
    rng = stage_rng(seed, f"room/{speaker}")
    decay = 10 ** (-3 * np.arange(length) / (RATE * seconds))
    impulse = rng.standard_normal(length) * decay
    impulse *= config["room_mix"] / max(np.linalg.norm(impulse), np.finfo(float).tiny)
    impulse[0] = 1.0
    for delay, gain in [(0.011, 0.28), (0.019, 0.17), (0.031, 0.09)]:
        index = round(delay * RATE)
        if index < length:
            impulse[index] += gain * config["room_mix"]
    return impulse


def _propagated(stems: list[Stem], config: dict, seed: int) -> np.ndarray:
    signals = {}
    starts = {}
    for stem in stems:
        speaker = stem.audio.target_speaker
        distance = config["distance_m"] if stem.distance_m is None else stem.distance_m
        if not np.isfinite(distance) or distance <= 0:
            raise ValueError("Speaker distance must be finite and positive")
        key = (speaker, distance)
        values = resample(stem.audio.samples, stem.audio.rate) / distance
        start = stem.start + round(distance / 343 * RATE)
        starts.setdefault(key, []).append((start, values))
    for (speaker, distance), parts in starts.items():
        signal = np.zeros(max(start + len(values) for start, values in parts))
        for start, values in parts:
            signal[start:start + len(values)] += values
        impulse = _room_impulse(config, seed, speaker)
        signals[(speaker, distance)] = fftconvolve(signal, impulse) if len(impulse) > 1 else signal
    result = np.zeros(max(map(len, signals.values())))
    for samples in signals.values():
        result[:len(samples)] += samples
    return result


def _band(samples: np.ndarray, frequencies=(300, 3400)) -> np.ndarray:
    return sosfilt(butter(3, frequencies, btype="bandpass", fs=RATE, output="sos"), samples)


def _active_mask(samples: np.ndarray) -> np.ndarray:
    size = RATE // 100
    padded = np.pad(samples, (0, (-len(samples)) % size))
    rms_values = np.sqrt(np.mean(padded.reshape(-1, size) ** 2, axis=1))
    return np.repeat(rms_values > max(1e-8, float(rms_values.max()) * 0.025), size)[:len(samples)]


def _cyclic(samples: np.ndarray, size: int, seed: int, stage: str) -> np.ndarray:
    offset = stage_rng(seed, stage).integers(0, len(samples))
    return samples[(np.arange(size) + offset) % len(samples)]


def _colored(size: int, seed: int, color: str) -> np.ndarray:
    white = stage_rng(seed, "ambient").standard_normal(size)
    # Causal filters give identical noise prefixes for paired takes of different lengths.
    if color == "brown":
        return lfilter([1], [1, -0.995], white)
    poles = [0.995, 0.975, 0.90, 0.55]
    return sum(lfilter([np.sqrt(1 - pole)], [1, -pole], white) for pole in poles)


def _noise_gain(reference: np.ndarray, background: np.ndarray, *, target_db: float, band: bool) -> float:
    background = background[:len(reference)]
    mask = _active_mask(reference)
    if not np.any(mask):
        raise ValueError("Noise scaling needs non-silent reference speech")
    speech = _band(reference) if band else reference
    noise = _band(background) if band else background
    speech_level, noise_level = rms(speech[mask]), rms(noise[mask])
    if not speech_level or not noise_level:
        raise ValueError("Noise scaling needs energy in the selected measurement band")
    return speech_level / noise_level * 10 ** (target_db / 20)


def _synthetic_babble(size: int, seed: int) -> np.ndarray:
    # Independent modulated formant bands approximate several distant talkers.
    time = np.arange(size) / RATE
    result = np.zeros(size)
    for index, bands in enumerate(((450, 1300), (530, 1750), (680, 2100), (410, 2450))):
        rng = stage_rng(seed, f"synthetic_babble/{index}")
        phase = rng.uniform(0, 2 * np.pi, 3)
        envelope = np.maximum(0, np.sin(2 * np.pi * (3.1 + index * 0.39) * time + phase[0])) ** 1.5
        envelope *= 0.55 + 0.45 * np.sin(2 * np.pi * (0.9 + 0.18 * index) * time + phase[1])
        pulse = 0.75 + 0.25 * np.sin(2 * np.pi * (110 + 19 * index) * time + phase[2])
        formants = _band(rng.standard_normal(size), bands)
        result += envelope * pulse * formants
    return result


def _room_noise(size: int, reference: np.ndarray, config: dict, seed: int, babble: list[Stem], impulses: list[Stem]) -> np.ndarray:
    length = max(size, len(reference))
    reference_extent = len(reference)
    result = np.zeros(length)
    if config["ambient_snr_db"] is not None:
        noise = _colored(length, seed, config["ambient"])
        result += noise * _noise_gain(reference, noise, target_db=-config["ambient_snr_db"], band=True)
    if config["hvac_db"] is not None:
        raw = stage_rng(seed, "hvac").standard_normal(length)
        noise = _band(raw, (20, 180))
        result += noise * _noise_gain(reference, noise, target_db=config["hvac_db"], band=False)
    if config["babble_snr_db"] is not None:
        tracks = [
            _cyclic(resample(stem.audio.samples, stem.audio.rate), length, seed, f"babble/{index}")
            for index, stem in enumerate(babble)
        ]
        noise = np.sum(tracks, axis=0) if tracks else _synthetic_babble(length, seed)
        result += noise * _noise_gain(reference, noise, target_db=-config["babble_snr_db"], band=True)
    if config["impulse_db"] is not None and (impulses or config["impulse_count"]):
        active = _active_mask(reference)
        if not active.any():
            raise ValueError("Impulse scaling needs non-silent reference speech")
        level = rms(reference[active]) * 10 ** (config["impulse_db"] / 20)
        rng = stage_rng(seed, "impulses")
        if impulses:
            events = [(stem.start, resample(stem.audio.samples, stem.audio.rate)) for stem in impulses]
        else:
            times = rng.integers(0, reference_extent, size=config["impulse_count"])
            tail = np.exp(-np.arange(1200) / 240)
            events = [(int(start), rng.standard_normal(tail.size) * tail) for start in times]
        for start, event in events:
            peak = float(np.max(np.abs(event)))
            if not peak or start >= length:
                continue
            tail = event[:length - start] * (level / peak)
            result[start:start + len(tail)] += tail
    return result[:size]


def _gain_control(samples: np.ndarray, config: dict) -> np.ndarray | float:
    if not config["agc"]:
        return 10 ** (config["preamp_db"] / 20)
    size = RATE // 50
    boundaries = np.arange(0, len(samples), size)
    levels = np.array([rms(samples[start:start + size]) for start in boundaries])
    target = np.clip(0.12 / np.maximum(0.01, levels), 0.15, 12)
    current = 1.0
    for index, value in enumerate(target):
        current += (value - current) * (0.55 if value < current else 0.18)
        target[index] = current
    return np.interp(np.arange(len(samples)), boundaries, target)


def _channel(samples: np.ndarray, config: dict, seed: int) -> np.ndarray:
    size = len(samples)
    if config["telephone"]:
        samples = resample(_band(samples), RATE, 8_000)
    if config["bits"] is not None:
        if config["mu_law"]:
            samples = np.sign(samples) * np.log1p(255 * np.abs(samples)) / np.log1p(255)
        levels = (1 << (config["bits"] - 1)) - 1
        if config["dither"]:
            rng = stage_rng(seed, "dither")
            samples += (rng.random(len(samples)) - rng.random(len(samples))) / levels
        samples = np.clip(np.rint(samples * levels), -levels, levels) / levels
        if config["mu_law"]:
            samples = np.sign(samples) * np.expm1(np.abs(samples) * np.log1p(255)) / 255
    if config["telephone"]:
        samples = resample(samples, 8_000)[:size]
    return samples


def _dropouts(samples: np.ndarray, config: dict, seed: int) -> tuple[np.ndarray, int]:
    if not config["dropout_probability"]:
        return samples, 0
    result = samples.copy()
    rng = stage_rng(seed, "packet")
    missing = 0
    dropped = False
    for start in range(0, len(result), RATE // 50):
        chance = config["dropout_continue"] if dropped else config["dropout_probability"]
        dropped = bool(rng.random() < chance)
        if dropped:
            fill = result[start - 1] if start and config["dropout_fill"] == "hold" else 0
            result[start:start + RATE // 50] = fill
            missing += 1
    return result, missing


def _snr(signal: np.ndarray, interference: np.ndarray, mask: np.ndarray) -> float | None:
    if not mask.any():
        return None
    s, n = rms(signal[mask]), rms(interference[mask])
    return float(20 * np.log10(s / n)) if s and n else None


def _stem_identity(stem: Stem) -> dict:
    return {
        "sha256": stem.source_sha256 or digest(stem.audio.samples.astype("<f8", copy=False).tobytes()),
        "rate": stem.audio.rate, "start": stem.start, "distance_m": stem.distance_m,
        "speakers": stem.audio.speaker_ids, "target": stem.audio.target_speaker,
    }


def render_key(stems: list[Stem], config: dict, seed: int, *, reference=(), babble=(), impulses=()) -> str:
    return digest(canonical_bytes({
        "stages": STAGES, "revision": REVISION, "config": config, "seed": seed,
        "stems": [_stem_identity(stem) for stem in stems],
        "reference": [_stem_identity(stem) for stem in reference],
        "babble": [_stem_identity(stem) for stem in babble],
        "impulses": [_stem_identity(stem) for stem in impulses],
    }))


def render(stems: list[Stem], config: dict, seed: int, *, reference=(), babble=(), impulses=()) -> tuple[Audio, dict]:
    if not stems:
        raise ValueError("Recording needs at least one dry stem")
    voices = tuple(dict.fromkeys(speaker for stem in stems for speaker in stem.audio.speaker_ids))
    study = [*stems, *reference]
    study_hashes = {_stem_identity(stem)["sha256"] for stem in study}
    if any(set(voices).intersection(stem.audio.speaker_ids) or _stem_identity(stem)["sha256"] in study_hashes
           for stem in babble):
        raise ValueError("Babble voices and audio must be outside the study")
    speech = _propagated(stems, config, seed)
    reference_audio = _propagated(list(reference), config, seed) if reference else speech
    noise = _room_noise(len(speech), reference_audio, config, seed, list(babble), list(impulses))
    speech_band_snr = _snr(_band(speech), _band(noise), _active_mask(speech))
    speech = _band(speech, config["mic_hz"])
    noise = _band(noise, config["mic_hz"])
    if config["self_noise_dbfs"] is not None:
        noise += stage_rng(seed, "self_noise").standard_normal(len(speech)) * 10 ** (config["self_noise_dbfs"] / 20)
    if config["hum_dbfs"] is not None:
        phase = 2 * np.pi * config["hum_hz"] * np.arange(len(speech)) / RATE
        noise += (np.sin(phase) + 0.35 * np.sin(2 * phase)) * 10 ** (config["hum_dbfs"] / 20)
    gain = _gain_control(speech + noise, config)
    samples = (speech + noise) * gain
    metadata = {
        "stages": STAGES, "dsp_revision": REVISION,
        "speech_band_snr_db": speech_band_snr,
        "pre_clip_snr_db": _snr(speech * gain, noise * gain, _active_mask(speech)),
        "pre_clip_over_full_scale_fraction": float(np.mean(np.abs(samples) > 1.0)),
        "preset": config["preset"], "intensity": config["intensity"],
        "babble_snr_db": config["babble_snr_db"],
    }
    samples = np.tanh(samples) if config["clip"] == "soft" else np.clip(samples, -1, 1)
    samples, missing = _dropouts(_channel(samples, config, seed), config, seed)
    pcm = pcm16_samples(samples)
    samples = pcm.astype(np.float64) / 32768
    metadata.update(
        final_dbfs=float(20 * np.log10(max(rms(samples), 1e-8))),
        clipped_fraction=float(np.mean((pcm == -32768) | (pcm == 32767))),
        missing_packets=missing,
    )
    return Audio(samples, RATE, voices, stems[0].audio.target_speaker), metadata


def render_cached(cache: Cache, stems: list[Stem], config: dict, seed: int, **sources) -> tuple[bytes, dict]:
    key = render_key(stems, config, seed, **sources)

    def compute() -> bytes:
        audio, metadata = render(stems, config, seed, **sources)
        return canonical_bytes(metadata) + b"\n" + encode_wav(audio)

    header, wav = cache.get(key, compute).split(b"\n", 1)
    return wav, json.loads(header) | {"render_sha256": key}
