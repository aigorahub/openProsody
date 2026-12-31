"""Content-addressed requests and atomic byte storage."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable


class OfflineMiss(ValueError):
    """The offline cache does not contain the requested stage result."""


def canonical_bytes(value: Any) -> bytes:
    """Encode requests and plans deterministically, without nonfinite numbers."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def request_key(
    *,
    stage: str,
    provider: str = "",
    api_version: str = "",
    model_id: str = "",
    voice: str = "",
    language: str = "",
    direction: str = "",
    generation_settings: Any = None,
    prompt: Any = None,
    criteria: Any = None,
    schema: Any = None,
    input_bytes: bytes = b"",
    transforms: Any = None,
    seed: int | None = None,
    adapter_version: str = "",
    extractor_revision: str = "",
) -> str:
    fields = locals()
    fields["input_bytes"] = digest(input_bytes)
    return digest(canonical_bytes(fields))


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(file_descriptor, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


class Cache:
    def __init__(self, root: Path, *, offline: bool = False):
        self.root = Path(root)
        self.offline = offline

    def _path(self, key: str) -> Path:
        if len(key) != 64 or any(character not in "0123456789abcdef" for character in key):
            raise ValueError("Invalid cache key")
        return self.root / key[:2] / key[2:]

    def read(self, key: str) -> bytes | None:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            return None

    def get(self, key: str, compute: Callable[[], bytes]) -> bytes:
        data = self.read(key)
        if data is not None:
            return data
        if self.offline:
            raise OfflineMiss(f"Offline cache miss for {key}")
        data = compute()
        write_bytes(self._path(key), data)
        return data
