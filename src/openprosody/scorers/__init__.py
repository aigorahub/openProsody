"""Reference audio and transcript scoring with replaceable rubrics."""

from __future__ import annotations

import base64
import json
import math

from ..analysis.tokens import views
from ..cache import canonical_bytes
from ..providers import Call, ProviderError, gemini_parts, gemini_url, make_call, resolve_identity, send
from ..schema import load_prompt


BUILTINS = {
    "direct_audio": "direct_audio",
    "annotated_verbatim": "prosody_transcript",
    "decision": "decision_rubric",
}


def strip_marks(transcript: str) -> str:
    return views(transcript)["plain"]


def scoring_call(
    scorer: dict, *, topic: str, language: str = "", audio: bytes | None = None,
    transcript: str | None = None, transforms: dict | None = None, voice: str = "",
    direction: str = "", seed: int | None = None, audio_mime: str = "audio/wav",
) -> Call:
    kind = scorer["type"]
    definition = scorer.get("definition")
    if definition is None:
        definition = load_prompt(scorer["prompt"].removeprefix("builtin:"))
    model = scorer["model"]
    prompt = definition["instruction"]
    criteria = definition.get("criteria", {})
    response_schema = definition.get("response_schema")
    context = f"{prompt}\nTopic: {topic}\nLanguage: {language or 'auto'}\nCriteria: {json.dumps(criteria, ensure_ascii=False)}"
    if kind == "decision" or audio is None:
        if transcript is None:
            raise ValueError("A transcript is required for this scorer")
        parts = [{"text": f"{context}\nTranscript:\n{transcript}"}]
        input_bytes = transcript.encode()
    else:
        input_bytes = audio
        parts = [{"text": context}, {"inlineData": {"mimeType": audio_mime, "data": base64.b64encode(audio).decode()}}]
    generation = {"temperature": 0, "responseMimeType": "application/json"}
    if response_schema is not None:
        generation["responseSchema"] = response_schema
    provider = scorer.get("provider", "gemini")
    if provider in ("openai_compat", "plugin"):
        use_audio = audio is not None and kind != "decision"
        capability = "chat_audio" if use_audio else "chat_text"
        identity = scorer.get("_identities", {}).get(capability) or resolve_identity(scorer, capability)
        message = [{"type": "text", "text": parts[0]["text"]}]
        if use_audio:
            if audio_mime != "audio/wav":
                raise ValueError("Open audio scorer requires WAV")
            message.append({"type": "input_audio", "input_audio": {
                "data": base64.b64encode(audio).decode(), "format": "wav",
            }})
        # Validate locally since supported response_format fields vary across servers.
        message[0]["text"] += "\nReturn a JSON object following this schema: " + json.dumps(response_schema)
        body = {"model": model, "messages": [{"role": "user", "content": message}], "temperature": 0}
        url = identity["endpoint"] + "/chat/completions" if provider == "openai_compat" else "plugin:score"
        return make_call(
            kind, provider, url, body, identity=identity, capability=capability, model_id=model,
            voice=voice, language=language, direction=direction, prompt=prompt, criteria=criteria,
            schema=response_schema, input_bytes=input_bytes, transforms=transforms, seed=seed,
        )
    return make_call(
        kind, "gemini", gemini_url(model),
        {"contents": [{"role": "user", "parts": parts}], "generationConfig": generation},
        model_id=model, voice=voice, language=language, direction=direction, prompt=prompt,
        criteria=criteria, schema=response_schema, input_bytes=input_bytes,
        transforms=transforms, seed=seed,
    )


def validate_response(value, schema: dict) -> None:
    kind = schema.get("type", "").lower()
    valid_types = {
        "object": (dict,), "array": (list,), "string": (str,), "integer": (int,),
        "number": (int, float), "boolean": (bool,), "null": (type(None),),
    }
    if value is None and schema.get("nullable") is True:
        return
    if kind and (kind not in valid_types or type(value) not in valid_types[kind]):
        raise ValueError("Response field has the wrong type")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("Response field is outside the selected options")
    if type(value) in (int, float) and (
        not math.isfinite(value)
        or value < schema.get("minimum", -math.inf) or value > schema.get("maximum", math.inf)
    ):
        raise ValueError("Response number is outside its schema bounds")
    if isinstance(value, dict):
        if set(schema.get("required", ())) - value.keys():
            raise ValueError("Response is missing a required field")
        for key, field in schema.get("properties", {}).items():
            if key in value:
                validate_response(value[key], field)
    elif isinstance(value, list) and "items" in schema:
        for item in value:
            validate_response(item, schema["items"])


def score(call: Call, transport=send) -> bytes:
    _, body = transport(call)
    try:
        if call.provider == "gemini":
            value = json.loads("".join(part.get("text", "") for part in gemini_parts(body)))
        elif call.provider == "openai_compat":
            value = json.loads(json.loads(body)["choices"][0]["message"]["content"])
        else:
            value = json.loads(body)
        if not isinstance(value, dict):
            raise ValueError
        if call.response_schema is not None:
            validate_response(value, call.response_schema)
        if "p_high" in value:
            probability = value["p_high"]
            if type(probability) not in (int, float) or not 0 <= probability <= 1:
                raise ValueError
        return canonical_bytes(value)
    except (TypeError, ValueError, KeyError, IndexError):
        raise ProviderError(f"{call.provider} returned invalid structured scoring output") from None
