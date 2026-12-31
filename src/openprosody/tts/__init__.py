"""Text-to-speech request construction and WAV adapters."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Iterable
from pathlib import Path
from threading import Lock
from urllib.parse import quote

from ..audio import pcm_to_wav, read_wav
from ..cache import Cache, digest
from ..providers import ELEVENLABS_ROOT, Call, ProviderError, gemini_parts, gemini_url, make_call, resolve_identity, send
from ..schema import require_out_of_study_babble


_eleven_lock = Lock()


def tts_call(spec: dict, *, seed: int = 0) -> Call:
    voice = spec["voice"]
    provider, model, voice_id = (voice[key] for key in ("provider", "model", "voice_id"))
    text = spec["text"]["text"]
    delivery = spec["delivery"]
    direction = delivery["direction"]
    language = spec["text"].get("language") or spec["text"].get("dialect") or voice.get("language", "")
    style = f"Speak in {language}. {direction}" if language else direction
    if provider == "gemini":
        url = gemini_url(model)
        body = {
            "contents": [{"role": "user", "parts": [{"text": text, "speechMetadata": {"style": style}}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_id}}},
            },
        }
    elif provider == "elevenlabs":
        url = f"{ELEVENLABS_ROOT}/text-to-speech/{quote(voice_id, safe='')}?output_format=pcm_24000"
        body = {"text": f"[{delivery.get('tag', direction)}] {text}", "model_id": model, "seed": seed % (2**32)}
        if language:
            body["language_code"] = language.split("-")[0]
    elif provider in ("openai_compat", "plugin"):
        identity = voice.get("_identity") or resolve_identity(voice, "tts")
        response_format = voice.get("response_format", "wav")
        if response_format not in ("wav", "pcm") or provider == "plugin" and response_format != "wav":
            raise ValueError("Open speech adapters support WAV and registered HTTP PCM")
        url = identity["endpoint"] + "/audio/speech" if provider == "openai_compat" else "plugin:tts"
        body = {"model": model, "input": text, "voice": voice_id, "response_format": response_format}
        if provider == "plugin" or identity.get("tts_instructions"):
            body["instructions"] = style
        return make_call(
            "tts", provider, url, body, identity=identity, capability="tts", model_id=model,
            voice=voice_id, language=language, direction=direction, input_bytes=text.encode(), seed=seed,
        )
    else:
        raise ValueError("Local WAV input does not use a TTS call")
    return make_call(
        "tts", provider, url, body, model_id=model, voice=voice_id, language=language,
        direction=direction, input_bytes=text.encode(), seed=seed,
    )


def check_cached_babble(cache: Cache, calls: Iterable[Call | None], babble: list[dict]) -> None:
    if not babble:
        return
    # A miss on the first take must not hide a collision in a later cached take.
    hashes = (
        digest(data) for call in calls
        if call is not None and (data := cache.read(call.key)) is not None
    )
    require_out_of_study_babble(babble, set(), hashes)


def _wav_from_provider(mime: str, data: bytes) -> bytes:
    media_type = mime.lower().partition(";")[0].strip()
    if data[:4] == b"RIFF" or media_type in {"audio/wav", "audio/x-wav", "audio/wave"}:
        read_wav(data, "provider")
        return data
    if media_type not in {"audio/l16", "audio/pcm", "audio/raw", "application/octet-stream"}:
        raise ProviderError(f"Unsupported TTS audio MIME type: {media_type}")
    parameters = dict(
        parameter.strip().split("=", 1) for parameter in mime.lower().split(";")[1:] if "=" in parameter
    )
    if parameters.get("rate", "24000").strip() != "24000" or parameters.get("channels", "1").strip() != "1":
        raise ProviderError("Expected 24 kHz mono PCM from the TTS provider")
    return pcm_to_wav(data)


def _gemini_audio(body: bytes) -> bytes:
    chunks = []
    kind = None
    for part in gemini_parts(body):
        inline = part.get("inlineData")
        if inline is None:
            continue
        if not isinstance(inline, dict):
            raise ProviderError("Gemini returned invalid audio data")
        mime = inline.get("mimeType", "")
        if not isinstance(mime, str):
            raise ProviderError("Gemini returned an invalid audio MIME type")
        media, _, parameters = mime.lower().partition(";")
        media = media.strip()
        if media in {"audio/wav", "audio/x-wav", "audio/wave"}:
            media = "wav"
        elif media == "audio/l16":
            media = "pcm"
            options = {name.strip(): value.strip() for name, _, value in (
                field.partition("=") for field in parameters.split(";") if "=" in field
            )}
            if options.get("rate", "24000") != "24000" or options.get("channels", "1") != "1":
                raise ProviderError("Expected 24 kHz mono Gemini PCM")
        else:
            raise ProviderError("Unsupported Gemini audio MIME type")
        if chunks and (kind != media or media == "wav"):
            raise ProviderError("Incompatible Gemini audio parts")
        kind = media
        try:
            chunk = base64.b64decode(inline["data"], validate=True)
        except (KeyError, TypeError, ValueError, binascii.Error):
            raise ProviderError("Gemini returned invalid audio encoding") from None
        if not chunk:
            raise ProviderError("Gemini returned an empty audio part")
        chunks.append(chunk)
    if not chunks:
        raise ProviderError("Gemini did not return audio")
    audio = b"".join(chunks)
    if kind == "pcm" and audio.startswith(b"RIFF"):
        raise ProviderError("Gemini labeled WAV bytes as raw PCM")
    try:
        if kind == "wav":
            read_wav(audio, "provider")
            return audio
        return pcm_to_wav(audio)
    except ValueError as error:
        raise ProviderError(f"Invalid Gemini audio: {error}") from None


def synthesize(call: Call, transport=send) -> bytes:
    if call.provider == "gemini":
        _, body = transport(call)
        return _gemini_audio(body)
    if call.provider == "elevenlabs":
        # One request at a time avoids an in-flight synthesis conflict on the same voice.
        with _eleven_lock:
            mime, body = transport(call)
        return _wav_from_provider(mime, body)
    if call.provider in ("openai_compat", "plugin"):
        import json

        mime, body = transport(call)
        if json.loads(call.body)["response_format"] == "wav":
            read_wav(body, "provider")
            return body
        if body[:4] == b"RIFF" or mime.lower().partition(";")[0] not in {
            "audio/pcm", "audio/l16", "audio/raw", "application/octet-stream",
        }:
            raise ProviderError("Expected registered raw PCM format")
        return pcm_to_wav(body, call.identity["pcm_rate"])
    raise ValueError("Unknown TTS provider")


def local_clip_name(clip: dict) -> str:
    parts = (clip["text"]["id"], clip["voice"]["voice_id"], clip["delivery"]["id"])
    return "~".join(quote(part, safe="").replace("~", "%7E") for part in parts)


def local_audio_path(folder: Path, clip_id: str) -> Path:
    if not clip_id or Path(clip_id).name != clip_id or clip_id in {".", ".."}:
        raise ValueError("Invalid local WAV clip ID")
    return folder / f"{clip_id}.wav"


def local_audio(folder: Path, clip_id: str, speaker_id: str) -> bytes:
    data = local_audio_path(folder, clip_id).read_bytes()
    read_wav(data, speaker_id)
    return data
