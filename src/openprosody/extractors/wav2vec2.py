"""Load the verified local snapshot for the optional speech emotion model."""

from __future__ import annotations

import hashlib
from math import gcd
from pathlib import Path

from scipy.signal import resample_poly

from ..audio import Audio


REPOSITORY = "ehcalabres/wav2vec2-lg-xlsr-en-speech-emotion-recognition"
REVISION = "0b687a633a0735ba2cf56ee3adc7fe879c6ff5fe"
FILES = {
    "config.json": "206e2a01f0b07012acfb6096ffb6131f3e2b11477581c34c9adc4bd557a3670e",
    "preprocessor_config.json": "60ca5a31e13f69ee2fbf147504c8676db5f6398fd7a6b12294341dff838edfcf",
    "model.safetensors": "8d4eafc05788748ddc78e84100f2ee1ea415c791bdca4ad73452a4091af8d8f3",
}


def verify_snapshot(path: Path) -> None:
    for name, expected in FILES.items():
        with (path / name).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != expected:
            raise ValueError(f"Checkpoint SHA256 mismatch for {name}")


def features(audio: Audio, *, snapshot: Path | None = None) -> dict[str, float]:
    try:
        import torch
        from huggingface_hub import snapshot_download
        from transformers import AutoFeatureExtractor, AutoModelForAudioClassification
    except ImportError:
        raise ValueError("Install openprosody[wav2vec2] for this extractor") from None
    if snapshot is None:
        snapshot = Path(snapshot_download(
            REPOSITORY, revision=REVISION, allow_patterns=list(FILES), local_files_only=True,
        ))
    verify_snapshot(snapshot)
    extractor = AutoFeatureExtractor.from_pretrained(snapshot, local_files_only=True, trust_remote_code=False)
    model = AutoModelForAudioClassification.from_pretrained(
        snapshot, local_files_only=True, trust_remote_code=False, use_safetensors=True, weights_only=True,
    )
    divisor = gcd(audio.rate, 16_000)
    samples = resample_poly(audio.samples, 16_000 // divisor, audio.rate // divisor)
    inputs = extractor(samples, sampling_rate=16_000, return_tensors="pt")
    with torch.inference_mode():
        probabilities = model(**inputs).logits.softmax(dim=-1)[0].tolist()
    return {model.config.id2label[index]: value for index, value in enumerate(probabilities)}
