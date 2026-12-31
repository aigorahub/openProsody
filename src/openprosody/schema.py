"""Load recipes and resolve the immutable inputs to a run."""

from __future__ import annotations

import csv
from copy import deepcopy
import io
import json
import math
import os
import re
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

from .cache import canonical_bytes, digest


PATTERNS = (
    "minimal_pairs", "negation_hedging", "involvement_ladder",
    "cross_dialect", "noise_crosstalk", "real_comments",
    "interview_simulation", "focus_group_simulation", "social_conversation",
)
PROMPTS = ("direct_audio", "prosody_transcript", "decision_rubric", "qualitative_evidence")
PII_COLUMNS = frozenset({
    "name", "first_name", "last_name", "full_name", "participant_name",
    "email", "email_address", "phone", "phone_number", "address", "street_address",
    "date_of_birth", "birthdate", "postal_code",
})
COMMENT_COLUMNS = frozenset({
    "id", "topic", "text", "language", "dialect", "liking_score", "expected", "control",
})
EXPECTED = {"high", "low"}
LEVELS = {"subtle", "conversational", "expressive"}
PROVIDERS = {"gemini", "elevenlabs", "local", "openai_compat", "plugin"}
EXTRACTORS = ("parselmouth", "opensmile", "wav2vec2")


class SchemaError(ValueError):
    """The recipe or its referenced data is invalid."""


def require_distinct(input_path: Path, output_path: Path) -> None:
    if input_path.resolve() == output_path.resolve() or (
        input_path.exists()
        and output_path.exists()
        and os.path.samefile(input_path, output_path)
    ):
        raise SchemaError("Input and output paths must refer to different files")


def yaml_mapping(data: str, description: str) -> dict[str, Any]:
    try:
        value = yaml.safe_load(data)
    except yaml.YAMLError as error:
        raise SchemaError(f"Invalid YAML in {description}") from error
    if not isinstance(value, dict):
        raise SchemaError(f"{description} must contain a YAML mapping")
    return value


def resource_text(directory: str, name: str) -> str:
    allowed = {"patterns": PATTERNS, "prompts": PROMPTS}
    if directory not in allowed or name not in allowed[directory]:
        raise SchemaError(f"Unknown {directory} resource: {name}")
    return files("openprosody").joinpath(directory, f"{name}.yaml").read_text(encoding="utf-8")


def load_prompt(name: str) -> dict[str, Any]:
    value = yaml_mapping(resource_text("prompts", name), name)
    for key in ("instruction", "criteria", "response_schema"):
        if not value.get(key):
            raise SchemaError(f"Prompt {name} needs {key}")
    return value


def normalized_column(name: str) -> str:
    return re.sub(r"[\s-]+", "_", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name.strip())).lower()


def validate_columns(names: list[str]) -> None:
    normalized = [normalized_column(name) for name in names]
    if set(normalized) & PII_COLUMNS:
        raise SchemaError("A comment column matches the PII column blocklist")
    if len(set(normalized)) != len(normalized) or set(normalized) - COMMENT_COLUMNS:
        raise SchemaError("Duplicate or unknown comment columns")
    if not {"id", "topic", "text"} <= set(normalized):
        raise SchemaError("Comment columns must include id, topic, and text")


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(items)
    if len(result) != len(items):
        raise SchemaError("Duplicate JSON object field")
    return result


def load_comments(path: Path, output_path: Path) -> tuple[list[dict], str]:
    require_distinct(path, output_path)
    data = path.read_bytes()
    text = data.decode("utf-8-sig")
    if path.suffix.lower() == ".csv":
        reader = csv.DictReader(io.StringIO(text, newline=""))
        validate_columns(reader.fieldnames or [])
        rows = list(reader)
    elif path.suffix.lower() == ".json":
        rows = json.loads(text, object_pairs_hook=_unique_object)
    else:
        raise SchemaError("Comments must use CSV or JSON")
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        raise SchemaError("Comments must contain at least one row")
    for row in rows:
        if None in row or (path.suffix.lower() == ".csv" and None in row.values()):
            raise SchemaError("Comment columns do not match the header")
        validate_columns(list(row))
    normalized = [
        {normalized_column(key): value for key, value in row.items() if value not in ("", None)}
        for row in rows
    ]
    if path.suffix.lower() == ".csv":
        for row in normalized:
            if "control" in row:
                flag = row["control"].strip().lower()
                if not flag:
                    del row["control"]
                elif flag in ("true", "false"):
                    row["control"] = flag == "true"
                else:
                    raise SchemaError("CSV control must be true or false")
    return normalized, digest(data)


def _required_text(item: dict, fields: tuple[str, ...], kind: str) -> None:
    for key in fields:
        if not isinstance(item.get(key), str) or not item[key].strip():
            raise SchemaError(f"{kind} needs non-empty {key}")


def _records(value: Any, name: str, *, empty: bool = False) -> list[dict]:
    if not isinstance(value, list) or (not value and not empty) or not all(
        isinstance(item, dict) for item in value
    ):
        raise SchemaError(f"{name} must contain {'zero or more' if empty else 'one or more'} objects")
    return value


def _unique(items: list[dict], key: str, name: str) -> set[str]:
    keys = {item[key] for item in items}
    if len(keys) != len(items):
        raise SchemaError(f"Duplicate {name}")
    return keys


def _label(value: Any) -> bool:
    return isinstance(value, str) and value in EXPECTED


def _score(value: Any, field: str) -> float:
    try:
        number = float(value)
    except (ValueError, TypeError) as error:
        raise SchemaError(f"{field} must be a finite number") from error
    if isinstance(value, bool) or not math.isfinite(number):
        raise SchemaError(f"{field} must be a finite number")
    return number


def check_keys(value: dict, fields: str, kind: str) -> None:
    unknown = set(value).difference(fields.split())
    if unknown:
        raise SchemaError(f"Unknown {kind} field")


def validate_audio_assets(items: list, kind: str) -> None:
    for item in _records(items, kind, empty=True):
        check_keys(item, "path speaker_id voice_id start_ms", kind)
        _required_text(item, ("path", "speaker_id"), "Audio asset")
        if "voice_id" in item:
            _required_text(item, ("voice_id",), "Audio asset")
        if type(item.get("start_ms", 0)) is not int or item.get("start_ms", 0) < 0:
            raise SchemaError("Audio asset start_ms must be a non-negative integer")


def resolve_audio_assets(items: list, directory: Path, protected: list[Path]) -> list[dict]:
    from .audio import read_wav

    records = []
    for item in items:
        path = (directory / item["path"]).resolve()
        for target in protected:
            require_distinct(path, target)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise SchemaError(f"Recording asset is missing: {item['path']}") from None
        read_wav(data, item["speaker_id"])
        records.append(item | {"path": str(path), "sha256": digest(data)})
    return records


def require_out_of_study_babble(records: list, study_ids: set, study_hashes=()) -> None:
    hashes = set(study_hashes)
    for item in records:
        if ({item["speaker_id"], item.get("voice_id")} & study_ids
                or item.get("sha256") in hashes):
            raise SchemaError("Babble voices and audio must be outside the study")


def validate_provider_reference(spec: dict) -> None:
    provider = spec["provider"]
    if provider == "openai_compat":
        _required_text(spec, ("profile_id",), "Endpoint")
    elif provider == "plugin":
        _required_text(spec, ("plugin_id",), "Plugin")
    if ("profile_id" in spec and provider != "openai_compat"
            or "plugin_id" in spec and provider != "plugin"):
        raise SchemaError("Provider reference does not match the selected adapter")


def _validate_texts(texts: list[dict], cutoff: Any) -> set[str]:
    for item in texts:
        check_keys(item, "id topic text language dialect expected liking_score control", "text")
        _required_text(item, ("id", "topic", "text"), "Text")
        if "control" in item and type(item["control"]) is not bool:
            raise SchemaError("control must be a boolean")
        for field in ("language", "dialect"):
            if field in item:
                _required_text(item, (field,), "Text")
        if "expected" in item and not _label(item["expected"]):
            raise SchemaError("Text expected must be high or low")
        if "liking_score" in item:
            score = _score(item["liking_score"], "liking_score")
            if "expected" not in item:
                if cutoff is None:
                    raise SchemaError("liking_score needs an explicit cutoff when expected is omitted")
                _score(cutoff, "liking_score_cutoff")
    return _unique(texts, "id", "text ID")


def validate_recipe(recipe: dict[str, Any], *, allow_comments: bool = False) -> dict[str, Any]:
    check_keys(recipe, "schema_version kind name question texts voices deliveries languages label_overrides "
               "transforms scorers output max_retries max_retakes seed extractors liking_score_cutoff "
               "local_audio default_tts_provider recording babble", "recipe")
    recipe = deepcopy(recipe)
    if recipe.get("kind", "clips") != "clips":
        raise SchemaError("Unknown recipe kind")
    if type(recipe.get("schema_version")) is not int or recipe["schema_version"] != 1:
        raise SchemaError("schema_version must be 1")
    _required_text(recipe, ("name", "question"), "Recipe")
    external = allow_comments and isinstance(recipe.get("texts"), str)
    texts = [] if external else _records(recipe.get("texts"), "texts")
    voices = _records(recipe.get("voices"), "voices")
    deliveries = _records(recipe.get("deliveries"), "deliveries")
    text_ids = _validate_texts(texts, recipe.get("liking_score_cutoff"))
    languages = recipe.get("languages")
    if not isinstance(languages, list) or not languages or any(
        not isinstance(language, str) or not language.strip() for language in languages
    ) or len(set(languages)) != len(languages):
        raise SchemaError("languages must contain distinct non-empty strings")
    for voice in voices:
        check_keys(voice, "provider model voice_id language profile_id plugin_id response_format", "voice")
        _required_text(voice, ("provider", "model", "voice_id"), "Voice")
        if voice["provider"] not in PROVIDERS:
            raise SchemaError("Unknown voice provider")
        validate_provider_reference(voice)
        if "response_format" in voice and (voice["provider"] not in ("openai_compat", "plugin")
                                            or voice["response_format"] not in ("wav", "pcm")):
            raise SchemaError("Invalid registered voice response format")
        if "language" in voice:
            _required_text(voice, ("language",), "Voice")
    voice_keys = {(v["provider"], v["model"], v["voice_id"], v.get("language")) for v in voices}
    if len(voice_keys) != len(voices):
        raise SchemaError("Duplicate voice profile")
    for delivery in deliveries:
        check_keys(delivery, "id direction expected level tag", "delivery")
        _required_text(delivery, ("id", "direction"), "Delivery")
        if "expected" in delivery and not _label(delivery["expected"]):
            raise SchemaError("Delivery expected must be high or low")
        if "level" in delivery and (
            not isinstance(delivery["level"], str) or delivery["level"] not in LEVELS
        ):
            raise SchemaError("Unknown delivery level")
    delivery_ids = _unique(deliveries, "id", "delivery ID")
    overrides = set()
    for item in _records(recipe.get("label_overrides", []), "label_overrides", empty=True):
        check_keys(item, "text_id delivery_id expected", "label override")
        _required_text(item, ("text_id", "delivery_id", "expected"), "Label override")
        key = (item["text_id"], item["delivery_id"])
        if (not external and key[0] not in text_ids) or key[1] not in delivery_ids or key in overrides:
            raise SchemaError("Label override targets an unknown or duplicate text/delivery pair")
        if not _label(item["expected"]):
            raise SchemaError("Label override expected must be high or low")
        overrides.add(key)
    for transform in _records(recipe.get("transforms", []), "transforms", empty=True):
        check_keys(transform, "type snr_db", "transform")
        if transform.get("type") not in ("noise", "overlap"):
            raise SchemaError("Unknown audio transform")
        if "snr_db" not in transform:
            raise SchemaError("Audio transform needs snr_db")
        transform["snr_db"] = _score(transform["snr_db"], "snr_db")
    scorer_types = set()
    for scorer in _records(recipe.get("scorers", []), "scorers", empty=True):
        check_keys(scorer, "type provider model prompt profile_id plugin_id", "scorer")
        _required_text(scorer, ("type", "provider", "model", "prompt"), "Scorer")
        if scorer["type"] in scorer_types:
            raise SchemaError("Scorer type names must be unique")
        scorer_types.add(scorer["type"])
        if scorer["provider"] not in ("gemini", "openai_compat", "plugin"):
            raise SchemaError("Unknown scorer provider")
        validate_provider_reference(scorer)
        if scorer["prompt"].startswith("builtin:"):
            load_prompt(scorer["prompt"].removeprefix("builtin:"))
    output = recipe.get("output")
    if not isinstance(output, dict):
        raise SchemaError("Recipe needs an output mapping")
    check_keys(output, "dir", "output")
    _required_text(output, ("dir",), "Output")
    for name in ("max_retries", "max_retakes"):
        value = recipe.get(name, 0)
        if type(value) is not int or value < 0:
            raise SchemaError(f"{name} must be a non-negative integer")
    if type(recipe.get("seed", 0)) is not int:
        raise SchemaError("seed must be an integer")
    if any(not any(voice_matches(text, voice) for voice in voices) for text in texts):
        raise SchemaError("A text has no matching voice language")
    validate_audio_assets(recipe.get("babble", []), "babble")
    if "recording" in recipe:
        from .audio.recording import resolve_recording

        for spec in recording_specs(recipe):
            resolve_recording(spec)
    extractors = recipe.get("extractors", [])
    if not isinstance(extractors, list) or any(name not in EXTRACTORS for name in extractors):
        raise SchemaError("extractors may include parselmouth, opensmile, and wav2vec2")
    if len(set(extractors)) != len(extractors):
        raise SchemaError("Duplicate extractor")
    if "decision" in scorer_types and "annotated_verbatim" not in scorer_types:
        raise SchemaError("Decision scoring needs the annotated_verbatim scorer")
    if recipe.get("max_retakes", 0) and "annotated_verbatim" not in scorer_types:
        raise SchemaError("Retakes need the annotated_verbatim scorer")
    return recipe


def voice_matches(text: dict, voice: dict) -> bool:
    text_language = text.get("language") or text.get("dialect")
    return text_language is None or text_language == voice.get("language")


def load_pattern(name: str) -> dict[str, Any]:
    recipe = yaml_mapping(resource_text("patterns", name), name)
    if recipe.get("kind") == "dialogue":
        from .dialogue import validate_dialogue

        return validate_dialogue(recipe)
    return validate_recipe(recipe)


def load_recipe(path: Path, *, output_override: Path | None = None) -> dict[str, Any]:
    path = path.resolve()
    if output_override is not None:
        require_distinct(path, output_override)
    raw = path.read_bytes()
    recipe = yaml_mapping(raw.decode("utf-8"), path.name)
    if recipe.get("kind") == "dialogue":
        return recipe | {"_source_sha256": digest(raw)}
    recipe = validate_recipe(recipe, allow_comments=True)
    output = recipe.get("output")
    if not isinstance(output, dict):
        raise SchemaError("Recipe needs an output mapping")
    _required_text(output, ("dir",), "Output")
    output_dir = (output_override or path.parent / output["dir"]).resolve()
    targets = (
        output_dir, output_dir / "manifest.json", output_dir / "evaluation.json", output_dir / "report.html",
    )
    for target in targets:
        require_distinct(path, target)
    recipe["output"] = {"dir": str(output_dir)}
    input_hashes = {"recipe": digest(raw)}
    input_paths = [str(path)]
    if "local_audio" in recipe:
        _required_text(recipe, ("local_audio",), "Recipe")
        folder = (path.parent / recipe["local_audio"]).resolve()
        for target in targets:
            require_distinct(folder, target)
        recipe["local_audio"] = str(folder)
    if isinstance(recipe.get("texts"), str):
        comments = path.parent / recipe["texts"]
        for target in targets:
            require_distinct(comments, target)
        recipe["texts"], input_hashes["comments"] = load_comments(comments, output_dir)
        input_paths.append(str(comments.resolve()))
        recipe = validate_recipe(recipe)
        recipe["external_comments"] = True
    for scorer in _records(recipe.get("scorers", []), "scorers", empty=True):
        _required_text(scorer, ("type", "prompt"), "Scorer")
        prompt = scorer["prompt"]
        if prompt.startswith("builtin:"):
            scorer["definition"] = load_prompt(prompt.removeprefix("builtin:"))
        else:
            prompt_path = path.parent / prompt
            for target in targets:
                require_distinct(prompt_path, target)
            input_paths.append(str(prompt_path.resolve()))
            definition = yaml_mapping(prompt_path.read_text(encoding="utf-8"), prompt_path.name)
            scorer["definition"] = definition.get(scorer["type"], definition)
            if not isinstance(scorer["definition"], dict):
                raise SchemaError("Custom prompt must contain a prompt mapping")
            _required_text(scorer["definition"], ("instruction",), "Custom prompt")
    if recipe.get("babble"):
        recipe["babble"] = resolve_audio_assets(recipe["babble"], path.parent, list(targets))
        input_paths.extend(record["path"] for record in recipe["babble"])
    recipe["input_hashes"] = input_hashes
    recipe["input_paths"] = input_paths
    return recipe


def clip_specs(recipe: dict) -> list[dict]:
    overrides = {
        (item["text_id"], item["delivery_id"]): item["expected"]
        for item in recipe.get("label_overrides", [])
    }
    clips = []
    for voice in recipe["voices"]:
        for text in recipe["texts"]:
            if not voice_matches(text, voice):
                continue
            for delivery in recipe["deliveries"]:
                profile = [voice["provider"], voice["model"], voice["voice_id"], voice.get("language")]
                if voice["provider"] in ("openai_compat", "plugin"):
                    profile.append(voice.get("profile_id") or voice["plugin_id"])
                clip_id = digest(canonical_bytes([profile, text["id"], delivery["id"]]))
                row_label = text.get("expected")
                if row_label is None and "liking_score" in text:
                    row_label = "high" if float(text["liking_score"]) >= float(recipe["liking_score_cutoff"]) else "low"
                expected = overrides.get((text["id"], delivery["id"]), row_label or delivery.get("expected"))
                clips.append({
                    "id": clip_id,
                    "text": text,
                    "voice": voice,
                    "delivery": delivery,
                    "expected": None if text.get("control") else expected,
                })
    return clips


def language_of(clip: dict) -> str:
    text, voice = clip["text"], clip["voice"]
    return text.get("language") or text.get("dialect") or voice.get("language", "")


def speaker_of(clip: dict) -> str:
    voice = clip["voice"]
    identity = voice.get("profile_id") or voice.get("plugin_id")
    return ":".join(str(item) for item in (voice["provider"], identity, voice["voice_id"]) if item is not None)


def variants_for(clips: list[dict], transforms: list[dict]) -> list[dict]:
    result = []
    names = [
        f"{transform['config']['preset']}/{transform['config']['intensity']}" if transform["type"] == "recording"
        else f"{transform['type']}_{i + 1}"
        for i, transform in enumerate(transforms)
    ]
    for clip in clips:
        result.append({"id": clip["id"], "source": clip["id"], "condition": "clean"})
        for index, transform in enumerate(transforms):
            kind = transform["type"]
            variant = {
                "id": digest(canonical_bytes([clip["id"], transform, index])),
                "source": clip["id"], "transform": transform,
                "condition": names[index] if names.count(names[index]) == 1 else f"{names[index]} #{index + 1}",
            }
            if kind == "overlap":
                other = next((
                    candidate for candidate in clips
                    if language_of(candidate) == language_of(clip)
                    and speaker_of(candidate) != speaker_of(clip)
                    and candidate["delivery"]["id"] == clip["delivery"]["id"]
                ), None)
                if other is None:
                    raise SchemaError("Overlap needs a second speaker in the same language and delivery")
                variant["other"] = other["id"]
            result.append(variant)
    return result


def recording_specs(recipe: dict) -> list:
    recording = recipe.get("recording", [])
    return recording if isinstance(recording, list) else [recording]


def resolved_plan(recipe: dict, *, offline: bool = False, score_local: bool = False) -> dict:
    from .providers import provider_identity

    recipe = deepcopy(recipe)
    clips = clip_specs(recipe)
    from .audio.recording import resolve_recording

    transforms = list(recipe.get("transforms", []))
    for spec in recording_specs(recipe):
        transforms.append({"type": "recording", "config": resolve_recording(spec)})
    variants = variants_for(clips, transforms)
    providers = {clip["voice"]["provider"] for clip in clips}
    providers.update(scorer["provider"] for scorer in recipe.get("scorers", []))
    by_id = {clip["id"]: clip for clip in clips}
    for variant in variants:
        contains_local = any(
            by_id[variant[field]]["voice"]["provider"] == "local"
            for field in ("source", "other") if field in variant
        )
        variant["score_enabled"] = score_local or not contains_local
    calls = []
    for clip in clips:
        provider = clip["voice"]["provider"]
        if provider != "local":
            calls.append({"stage": "tts", "provider": provider, "clip": clip["id"]})
    for variant in variants:
        if not variant["score_enabled"]:
            continue
        for scorer in recipe.get("scorers", []):
            stages = ("decision_plain", "decision_annotated") if scorer["type"] == "decision" else (scorer["type"],)
            for stage in stages:
                calls.append({"stage": stage, "provider": scorer["provider"], "clip": variant["id"]})
    retry_count = recipe.get("max_retries", 0)
    retake_count = recipe.get("max_retakes", 0)
    retake_calls = sum(call["stage"] == "tts" for call in calls) * retake_count * 2
    plan = {
        "offline": offline,
        "score_local": score_local,
        "provider_identities": {
            provider: provider_identity(provider)
            for provider in sorted(providers - {"openai_compat", "plugin"})
        },
        "recipe": recipe,
        "clips": clips,
        "variants": variants,
        "planned_calls": calls,
        "max_retries_per_call": retry_count,
        "max_retakes_per_clip": retake_count,
        "planned_retake_calls": retake_calls,
        "max_paid_calls": 0 if offline else (len(calls) + retake_calls) * (1 + retry_count),
    }
    return {"plan_hash": digest(canonical_bytes(plan)), **plan}
