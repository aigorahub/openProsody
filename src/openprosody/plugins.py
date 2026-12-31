"""Operator-owned provider profiles and local plugin registrations."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit


CAPABILITIES = {"tts", "chat_text", "chat_audio", "decision_pmf"}
CALLABLES = {}


def register_callable(plugin_id: str, revision: str, capabilities, callback) -> None:
    if not plugin_id or not revision or not callable(callback):
        raise ValueError("A callable plugin needs an ID, revision, and callable")
    if plugin_id in CALLABLES or not capabilities or set(capabilities) - CAPABILITIES:
        raise ValueError("Duplicate callable plugin or unsupported capability")
    CALLABLES[plugin_id] = (revision, tuple(sorted(set(capabilities))), callback)


def _operator_config() -> dict:
    path = os.environ.get("OPENPROSODY_PROFILES")
    if not path:
        return {}
    data = json.loads(Path(path).expanduser().read_text())
    if not isinstance(data, dict) or set(data) - {"profiles", "plugins"}:
        raise ValueError("Invalid operator profiles file")
    return data


def _origin(endpoint: str) -> str:
    parts = urlsplit(endpoint)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment or any(
                character.isspace() or character == "\\" for character in endpoint
            ) or any(piece in (".", "..") for piece in parts.path.split("/"))):
        raise ValueError("Invalid operator endpoint")
    port = parts.port
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{parts.scheme}://{host}{f':{port}' if port else ''}"


def profile_identity(profile_id: str, capability: str) -> dict:
    profile = _operator_config().get("profiles", {}).get(profile_id)
    if not isinstance(profile, dict):
        raise ValueError("Unknown operator endpoint profile")
    if set(profile) - {"revision", "base_url", "capabilities", "api_key_env", "pcm_rate", "tts_instructions"}:
        raise ValueError("Unknown operator endpoint profile setting")
    endpoint, revision, capabilities = (
        profile.get("base_url"), profile.get("revision"), profile.get("capabilities")
    )
    if not isinstance(endpoint, str) or not isinstance(revision, str) or not revision.strip():
        raise ValueError("Endpoint and revision are required")
    if not isinstance(capabilities, list) or any(
        not isinstance(item, str) or item not in CAPABILITIES for item in capabilities
    ) or capability not in capabilities:
        raise ValueError(f"Endpoint lacks {capability} capability")
    origin = _origin(endpoint)
    auth = profile.get("api_key_env")
    if auth is not None:
        if not isinstance(auth, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", auth):
            raise ValueError("Invalid operator credential variable")
        if origin.startswith("http:"):
            host = urlsplit(origin).hostname
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = host == "localhost"
            if not loopback:
                raise ValueError("Credential-bearing non-loopback endpoints require HTTPS")
    rate = profile.get("pcm_rate", 24_000)
    if type(rate) is not int or rate <= 0 or type(profile.get("tts_instructions", False)) is not bool:
        raise ValueError("Invalid operator speech setting")
    return {
        "profile_id": profile_id, "revision": revision, "origin": origin,
        "endpoint": endpoint.rstrip("/"), "capabilities": sorted(set(capabilities)),
        "api_key_env": auth, "pcm_rate": rate, "tts_instructions": profile.get("tts_instructions", False),
    }


def _binary_identity(path: Path) -> str:
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("Plugin executable is missing or not executable")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def plugin_identity(plugin_id: str, capability: str) -> dict:
    if plugin_id in CALLABLES:
        revision, capabilities, _ = CALLABLES[plugin_id]
        if capability not in capabilities:
            raise ValueError(f"Plugin lacks {capability} capability")
        return {"plugin_id": plugin_id, "revision": revision, "capabilities": list(capabilities)}
    plugin = _operator_config().get("plugins", {}).get(plugin_id)
    required = {"argv", "revision", "capabilities"}
    if not isinstance(plugin, dict) or not required <= set(plugin) or set(plugin) - required - {"timeout"}:
        raise ValueError("Unknown operator plugin command")
    argv, revision, capabilities = plugin["argv"], plugin["revision"], plugin["capabilities"]
    if (not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and arg for arg in argv)
            or not Path(argv[0]).is_absolute() or not isinstance(revision, str) or not revision.strip()
            or not isinstance(capabilities, list) or capability not in capabilities or any(
                not isinstance(item, str) or item not in CAPABILITIES for item in capabilities)):
        raise ValueError("Invalid operator plugin command or capability")
    timeout = plugin.get("timeout", 60)
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Plugin timeout must be finite and positive")
    argv = [str(Path(argv[0]).resolve()), *argv[1:]]
    return {
        "plugin_id": plugin_id, "revision": revision, "capabilities": sorted(set(capabilities)), "argv": argv,
        "executable_sha256": _binary_identity(Path(argv[0])), "timeout": timeout,
    }


def invoke(identity: dict, capability: str, data: bytes) -> tuple[str, bytes]:
    if plugin_identity(identity["plugin_id"], capability) != identity:
        raise ValueError("Operator plugin changed after confirmation")
    if "argv" not in identity:
        result = CALLABLES[identity["plugin_id"]][2](json.loads(data))
        if not isinstance(result, bytes):
            raise ValueError("Operator callable must return bytes")
    else:
        # The recipe is stdin data. The operator owns argv, revision and executable.
        try:
            response = subprocess.run(identity["argv"], input=data, capture_output=True,
                                      timeout=identity["timeout"], env={"PATH": os.defpath}, check=False)
        except subprocess.TimeoutExpired:
            from .providers import ProviderError

            raise ProviderError("Operator plugin timed out") from None
        if response.returncode:
            raise ValueError("Operator plugin exited with an error")
        result = response.stdout
    return ("audio/wav" if capability == "tts" else "application/json"), result
