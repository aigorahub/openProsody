"""HTTPS boundary shared by the speech and scoring adapters."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from http.client import IncompleteRead
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .cache import canonical_bytes, request_key


GEMINI_ROOT = "https://generativelanguage.googleapis.com/v1beta"
ELEVENLABS_ROOT = "https://api.elevenlabs.io/v1"


class ProviderError(ValueError):
    def __init__(self, message: str, *, retryable: bool = False, status: int | None = None, retry_after: float = 0):
        super().__init__(message)
        self.retryable = retryable
        self.status = status
        self.retry_after = retry_after


@dataclass(frozen=True)
class Call:
    provider: str
    url: str
    body: bytes
    key: str
    response_schema: dict | None = None
    identity: dict | None = None
    capability: str | None = None


def gemini_url(model_id: str) -> str:
    return f"{GEMINI_ROOT}/models/{quote(model_id, safe='')}:generateContent"


def provider_identity(provider: str) -> dict:
    origins = {"gemini": GEMINI_ROOT, "elevenlabs": ELEVENLABS_ROOT, "local": "local:wav"}
    return {"profile_id": provider, "endpoint": origins[provider], "revision": "1"}


def resolve_identity(spec: dict, capability: str) -> dict:
    provider = spec["provider"]
    if provider == "openai_compat":
        from .plugins import profile_identity

        return profile_identity(spec["profile_id"], capability)
    if provider == "plugin":
        from .plugins import plugin_identity

        return plugin_identity(spec["plugin_id"], capability)
    return provider_identity(provider)


def make_call(
    stage: str, provider: str, url: str, body: dict, *,
    identity: dict | None = None, capability: str | None = None, **fields: Any,
) -> Call:
    data = canonical_bytes(body)
    identity = identity or provider_identity(provider)
    key = request_key(
        stage=stage, provider=provider, api_version="v1beta" if provider == "gemini" else "v1",
        adapter_version="1", generation_settings={"url": url, "body": body, "identity": identity, "capability": capability}, **fields,
    )
    return Call(provider, url, data, key, fields.get("schema"), identity, capability)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send(call: Call) -> tuple[str, bytes]:
    if call.provider == "plugin":
        from .plugins import invoke

        if call.identity is None or call.capability is None:
            raise ProviderError("Missing registered plugin identity")
        return invoke(call.identity, call.capability, call.body)
    if call.provider == "gemini" and call.url.startswith(GEMINI_ROOT + "/"):
        token = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        headers = {"x-goog-api-key": token}
    elif call.provider == "elevenlabs" and call.url.startswith(ELEVENLABS_ROOT + "/"):
        token = os.environ.get("ELEVENLABS_API_KEY")
        headers = {"xi-api-key": token}
    elif call.provider == "openai_compat":
        from .plugins import profile_identity

        if call.identity is None or call.capability is None:
            raise ProviderError("Missing registered endpoint identity")
        current = profile_identity(call.identity["profile_id"], call.capability)
        route = "/audio/speech" if call.capability == "tts" else "/chat/completions"
        if current != call.identity or call.url != current["endpoint"] + route:
            raise ProviderError("Endpoint changed after confirmation or does not match the registered profile")
        environment = current["api_key_env"]
        token = os.environ.get(environment) if environment else None
        if environment and not token:
            raise ProviderError("Missing API key for the registered profile")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
    else:
        raise ProviderError("Provider URL does not match the adapter origin")
    if call.provider != "openai_compat" and not token:
        raise ProviderError(f"Missing API key for {call.provider}")
    request = Request(call.url, call.body, headers | {"Content-Type": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=60) as response:
            return response.headers.get("Content-Type", ""), response.read()
    except HTTPError as error:
        status = error.code
        try:
            retry_after = max(0, min(60, float(error.headers.get("Retry-After", "0"))))
        except (AttributeError, ValueError):
            retry_after = 0
        error.close()
        raise ProviderError(
            f"{call.provider} returned HTTP {status}", retryable=status in (408, 409, 429) or status >= 500,
            status=status, retry_after=retry_after,
        ) from None
    except (URLError, TimeoutError, IncompleteRead):
        raise ProviderError(f"{call.provider} transport failure", retryable=True) from None


def gemini_parts(data: bytes) -> list[dict]:
    try:
        parts = json.loads(data)["candidates"][0]["content"]["parts"]
        if not isinstance(parts, list) or not all(isinstance(part, dict) for part in parts):
            raise TypeError
        return [part for part in parts if not part.get("thought")]
    except (KeyError, IndexError, TypeError, ValueError):
        raise ProviderError("Gemini did not return response parts") from None
