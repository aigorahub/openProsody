"""Core acoustic and text measurements plus optional extractor adapters."""

from __future__ import annotations

import re
import warnings

import numpy as np
from scipy.signal import correlate

from ..audio import Audio, rms


PARSELMOUTH_NOTICE = "Praat-Parselmouth is licensed under GPLv3."
OPENSMILE_NOTICE = (
    "openSMILE uses the audEERING Research License. "
    "Commercial product use requires a separate license."
)
POSITIVE = frozenset({"like", "liked", "love", "loved", "enjoy", "enjoyed", "good", "great", "pleased", "pleasant"})
NEGATIVE = frozenset({"dislike", "disliked", "hate", "hated", "bad", "terrible", "unpleasant", "bitter", "awful"})
NEGATION = frozenset({"not", "no", "never", "cannot", "hardly"})


def core_acoustics(audio: Audio) -> dict:
    samples, rate = audio.samples, audio.rate
    activity = np.flatnonzero(samples)
    # Anchor the frame grid to the first recorded signal, including when a file is padded.
    active = samples[activity[0]:activity[-1] + 1] if activity.size else samples[:0]
    frame_size, hop = max(1, round(0.04 * rate)), max(1, round(0.01 * rate))
    min_lag, max_lag = max(1, int(rate / 500)), min(frame_size - 1, int(rate / 70))
    pitch, intensity = [], []
    peak_level = float(np.max(np.abs(active))) if active.size else 0.0
    activity_floor = max(peak_level * 0.01, 10 ** (-70 / 20))
    for start in range(0, max(1, len(active) - frame_size + 1) if active.size else 0, hop):
        frame = active[start:start + frame_size]
        energy = rms(frame)
        if energy < activity_floor:
            continue
        intensity.append(20 * np.log10(energy))
        if len(frame) <= max_lag or max_lag <= min_lag:
            continue
        centered = frame - frame.mean()
        correlation = correlate(centered, centered, mode="full", method="fft")[len(frame) - 1:]
        if correlation[0] > 0:
            selection = correlation[min_lag:max_lag + 1]
            peak_lag = int(selection.argmax()) + min_lag
            if correlation[peak_lag] >= 0.45 * correlation[0]:
                pitch.append(rate / peak_lag)
    return {
        "duration_s": float(len(samples) / rate),
        "rms_dbfs": float(20 * np.log10(max(rms(samples), 1e-8))),
        "intensity_range_dbfs": float(np.ptp(np.percentile(intensity, [5, 95]))) if intensity else None,
        "intensity_mean_db": float(np.mean(intensity)) if intensity else None,
        "pitch_min_hz": min(pitch, default=None),
        "pitch_max_hz": max(pitch, default=None),
        "pitch_sd_hz": float(np.std(pitch)) if pitch else None,
    }


def proxy_lexicon(text: str) -> dict:
    words = re.findall(r"[^\W_]+(?:['’][^\W_]+)?", text.casefold())
    positive = negative = flipped = 0
    for index, word in enumerate(words):
        polarity = int(word in POSITIVE) - int(word in NEGATIVE)
        previous = words[max(0, index - 3):index]
        negations = sum(token in NEGATION or token.endswith(("n't", "n’t")) for token in previous)
        if polarity and negations % 2:
            polarity = -polarity
            flipped += 1
        positive += polarity > 0
        negative += polarity < 0
    return {"positive": positive, "negative": negative, "negation_flips": flipped}


def parselmouth_features(audio: Audio) -> dict:
    try:
        import parselmouth
    except ImportError:
        raise ValueError("Install openprosody[parselmouth] for this extractor") from None
    warnings.warn(PARSELMOUTH_NOTICE, stacklevel=2)
    sound = parselmouth.Sound(audio.samples, sampling_frequency=audio.rate)
    pitch = sound.to_pitch().selected_array["frequency"]
    pitch = pitch[pitch > 0]
    levels = sound.to_intensity().values
    return {
        "pitch_min_hz": float(pitch.min()) if pitch.size else None,
        "pitch_max_hz": float(pitch.max()) if pitch.size else None,
        "pitch_sd_hz": float(pitch.std()) if pitch.size else None,
        "intensity_mean_db": float(levels.mean()),
    }


def opensmile_features(audio: Audio) -> dict:
    try:
        import opensmile
    except ImportError:
        raise ValueError("Install openprosody[opensmile] for this extractor") from None
    warnings.warn(OPENSMILE_NOTICE, stacklevel=2)
    engine = opensmile.Smile(
        feature_set=opensmile.FeatureSet.eGeMAPSv02,
        feature_level=opensmile.FeatureLevel.Functionals,
    )
    return {key: float(value) for key, value in engine.process_signal(audio.samples, audio.rate).iloc[0].items()}
