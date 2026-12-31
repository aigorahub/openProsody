"""Transcribe bounded audio windows with a reusable speaker anchor."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math

import numpy as np

from ..audio import Audio, encode_wav, read_wav
from ..cache import Cache
from ..scorers import score, scoring_call


@dataclass(frozen=True)
class Window:
    start: int
    end: int
    anchor: int


def windows(samples: int, rate: int) -> list[Window]:
    if type(samples) is not int or type(rate) is not int or samples <= 0 or rate <= 0:
        raise ValueError("Windowing requires a positive sample count and rate")
    size = 600 * rate
    return [
        Window(start, min(start + size, samples), min(300 * rate, start) if start else 0)
        for start in range(0, samples, size)
    ]


def rebase_segments(local_segments: list[dict], window: Window, rate: int) -> list[dict]:
    rows = []
    available = window.anchor + window.end - window.start
    lower, upper = window.anchor / rate, available / rate
    tolerance = 0.25
    for index, segment in enumerate(local_segments):
        start, end = segment.get("start"), segment.get("end")
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or not math.isfinite(start) or not math.isfinite(end)
                or not start < end or end > upper + tolerance or start < -tolerance):
            raise ValueError("Transcript segment timestamp is outside its attached window")
        if start < lower - tolerance:
            raise ValueError("Transcript includes words from the speaker anchor")
        first = max(window.anchor, round(start * rate))
        last = min(available, round(end * rate))
        if last <= first and (end <= lower or start >= upper):
            continue
        speaker, text = segment.get("speaker"), segment.get("text")
        if (speaker is not None and (not isinstance(speaker, str) or not speaker.strip())
                or not isinstance(text, str) or not text.strip() or last <= first):
            raise ValueError("Invalid transcript segment")
        offset = window.start - window.anchor
        rows.append({
            "segment_id": f"{window.start}:{index}",
            "start_sample": offset + first, "end_sample": offset + last,
            "speaker": speaker, "text": text,
        })
    return sorted(rows, key=lambda row: row["start_sample"])


SEGMENT_SCHEMA = {
    "type": "OBJECT",
    "properties": {"segments": {"type": "ARRAY", "items": {
        "type": "OBJECT",
        "properties": {
            "start": {"type": "NUMBER"}, "end": {"type": "NUMBER"},
            "speaker": {"type": "STRING", "nullable": True}, "text": {"type": "STRING"},
        },
        "required": ["start", "end", "speaker", "text"],
    }}},
    "required": ["segments"],
}


def transcribe(audio: bytes, cache: Cache, transport, *, model="gemini-4-carbon") -> dict:
    source = read_wav(audio, "recording")
    result = []
    known = set()
    for window in windows(len(source.samples), source.rate):
        samples = np.concatenate((source.samples[:window.anchor], source.samples[window.start:window.end]))
        data = encode_wav(Audio(samples, source.rate, source.speaker_ids, source.target_speaker))
        introduction = window.anchor / source.rate
        rubric = {
            "instruction": (
                "Write the exact words heard in chronological segments. Preserve false starts, repeated words, "
                "and short simultaneous replies as separate segments. Use stable speaker IDs, or null for an "
                "unassignable sound. In brackets mark audible changes, such as laughter or softer speech, "
                "separately from inferred affect, such as hesitant or warm. Mark stress with *word*, "
                "elongation with wo::rd, and measurable pause length in seconds with (0.5s). "
                f"Use times in seconds from the attached audio. Start transcription at {introduction:g}s. "
                "The prefix before that time provides speaker context only."
            ),
            "criteria": {"known_speakers": sorted(known)},
            "response_schema": SEGMENT_SCHEMA,
        }
        call = scoring_call({"type": "transcript_window", "model": model, "definition": rubric},
                            topic="speaker-aligned transcript", audio=data)

        def compute():
            raw = score(call, transport)
            rebase_segments(json.loads(raw)["segments"], window, source.rate)
            return raw

        segments = rebase_segments(json.loads(cache.get(call.key, compute))["segments"], window, source.rate)
        known.update(segment["speaker"] for segment in segments if segment["speaker"] is not None)
        result.extend(segments)
    return {"schema_version": 1, "sample_rate": source.rate, "segments": result}
