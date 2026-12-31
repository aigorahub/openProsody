"""Resolve, confirm, and execute a bounded study."""

from __future__ import annotations

import json
import time
from collections import Counter
from math import gcd
from pathlib import Path
from typing import Callable, Iterator

from scipy.signal import resample_poly

from .audio import Audio, encode_wav, noise, overlap, read_wav, rms
from .audio.recording import Stem, load_stem, render_cached
from .cache import Cache, canonical_bytes, digest, request_key, write_bytes
from .eval import heard_word_match
from .extractors import core_acoustics, opensmile_features, parselmouth_features, proxy_lexicon
from .extractors.wav2vec2 import REVISION as WAV2VEC2_REVISION
from .extractors.wav2vec2 import features as wav2vec2_features
from .providers import Call, ProviderError, resolve_identity, send
from .schema import language_of, load_recipe, require_distinct, require_out_of_study_babble, resolved_plan, speaker_of
from .scorers import score, scoring_call, strip_marks, validate_response
from .tts import check_cached_babble, local_audio_path, local_clip_name, synthesize, tts_call


class SpendError(ValueError):
    """The current operation exceeds the confirmed plan."""


def resolve_run(
    source: Path, *, output: Path | None = None, offline: bool = False,
    provider: str | None = None, score_local: bool = False,
) -> dict:
    recipe = load_recipe(source, output_override=output)
    if recipe.get("kind") == "dialogue":
        from .dialogue import resolve_dialogue

        if provider not in (None, "all"):
            raise ValueError("Select dialogue providers in the participant list")
        recipe_sha = recipe.pop("_source_sha256")
        return resolve_dialogue(source.resolve(), recipe, output=output, offline=offline,
                                score_local=score_local, recipe_sha256=recipe_sha)
    selected = provider or recipe.get("default_tts_provider", "all")
    if selected != "all":
        recipe["voices"] = [voice for voice in recipe["voices"] if voice["provider"] == selected]
    if not recipe["voices"]:
        raise ValueError("No configured voices match the selected provider")
    for voice in recipe["voices"]:
        if voice["provider"] in ("openai_compat", "plugin"):
            voice["_identity"] = resolve_identity(voice, "tts")
    for scorer in recipe.get("scorers", []):
        if scorer["provider"] in ("openai_compat", "plugin"):
            capability = "chat_text" if scorer["type"] == "decision" else "chat_audio"
            scorer["_identities"] = {capability: resolve_identity(scorer, capability)}
    plan = resolved_plan(recipe, offline=offline, score_local=score_local)
    if {clip["text"]["id"] for clip in plan["clips"]} != {text["id"] for text in recipe["texts"]}:
        raise ValueError("The selected provider has no matching voice for a text")
    out = Path(recipe["output"]["dir"])
    if any(path.exists() and not path.is_dir() for path in (out, out / "audio")):
        raise ValueError("Run output and audio paths must be directories")
    targets = [out / name for name in ("manifest.json", "evaluation.json", "report.html")]
    for path in recipe["input_paths"]:
        for target in targets:
            require_distinct(Path(path), target)
    local_files = {}
    local_paths = []
    for clip in plan["clips"]:
        if clip["voice"]["provider"] != "local":
            continue
        if "local_audio" not in recipe:
            raise ValueError("Local voices need a local_audio WAV directory")
        path = local_audio_path(Path(recipe["local_audio"]), local_clip_name(clip))
        for target in targets:
            require_distinct(path, target)
        local_files[clip["id"]] = digest(path.read_bytes())
        local_paths.append(str(path.resolve()))
    identities = {voice["voice_id"] for voice in recipe["voices"]}
    identities.update(speaker_of(clip) for clip in plan["clips"])
    require_out_of_study_babble(recipe.get("babble", []), identities, local_files.values())
    if local_files:
        recipe["local_sha256"] = local_files
        recipe["input_paths"] += local_paths
        plan = resolved_plan(recipe, offline=offline, score_local=score_local)
    return plan


def summary(plan: dict) -> dict:
    recipe = plan["recipe"]
    notices = []
    if recipe.get("external_comments") and any(
        clip["expected"] is None for clip in plan["clips"] if not clip["text"].get("control")
    ):
        notices.append("Some comments lack evaluation labels. You can run the study and add labels before evaluation.")
    if (any("language" not in voice for voice in recipe.get("voices", []))
            and any(text.get("language") or text.get("dialect") for text in recipe.get("texts", []))):
        notices.append("Voices without a language are skipped for texts with a language or dialect tag.")
    return {
        "plan_hash": plan["plan_hash"],
        "offline": plan["offline"],
        "output": plan["recipe"]["output"]["dir"],
        "notices": notices,
        "clips": len(plan["variants"]),
        "provider_calls": dict(Counter(job["provider"] for job in plan["planned_calls"])),
        "planned_calls": plan["planned_calls"],
        "planned_retake_calls": plan["planned_retake_calls"],
        "max_retries_per_call": plan["max_retries_per_call"],
        "max_retakes_per_clip": plan["max_retakes_per_clip"],
        "max_paid_calls": plan["max_paid_calls"],
    }


class Budget:
    def __init__(self, plan: dict, transport: Callable):
        self.remaining = plan["max_paid_calls"]
        self.retries = plan["max_retries_per_call"]
        self.transport = transport

    def request(self, call: Call) -> tuple[str, bytes]:
        for attempt in range(self.retries + 1):
            if not self.remaining:
                raise SpendError("Confirmed paid call cap exhausted")
            self.remaining -= 1
            try:
                return self.transport(call)
            except ProviderError as error:
                if not error.retryable:
                    raise
                if attempt == self.retries:
                    raise SpendError(f"Confirmed retry cap exhausted after {error}") from None
                if error.status == 429:
                    time.sleep(min(60, max(error.retry_after, 0.5 * 2 ** min(attempt, 7))))
        raise AssertionError("Retry loop must return or raise")


def run_confirmed(
    resolve: Callable[[], dict], confirmed_hash: str, cache_root: Path,
    *, transport: Callable | None = None,
) -> dict:
    plan = resolve()
    material = {key: value for key, value in plan.items() if key != "plan_hash"}
    if plan["plan_hash"] != confirmed_hash or digest(canonical_bytes(material)) != confirmed_hash:
        raise SpendError("Plan changed after confirmation. Preview the new plan before running.")
    if plan.get("kind") == "analysis":
        from .analysis.pipeline import execute_analysis

        return execute_analysis(plan, cache_root, transport or send)
    if plan.get("kind") == "dialogue":
        from .dialogue import execute_dialogue

        return execute_dialogue(plan, cache_root, transport or send)
    return _run(plan, cache_root, transport or send)


def _provider_score(
    scorer: dict, clip: dict, data: bytes, transform: dict | None,
    cache: Cache, budget: Budget, *, seed: int, transcript: str | None = None,
) -> dict:
    call = scoring_call(
        scorer, topic=clip["text"]["topic"], language=language_of(clip), audio=data,
        transcript=transcript, transforms=transform, voice=speaker_of(clip),
        direction=clip["delivery"]["direction"], seed=seed,
    )
    def compute() -> bytes:
        data = score(call, budget.request)
        _validated_score(scorer["type"], data)
        return data

    value = _validated_score(scorer["type"], cache.get(call.key, compute))
    if call.response_schema is not None:
        validate_response(value, call.response_schema)
    return value


def _validated_score(kind: str, data: bytes) -> dict:
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ProviderError("Scorer did not return an object")
    if kind == "annotated_verbatim":
        if not isinstance(value.get("transcript"), str) or not value["transcript"].strip():
            raise ProviderError("Scorer did not return a transcript")
    elif kind in {"direct_audio", "decision"}:
        if type(value.get("p_high")) not in (float, int) or not 0 <= value["p_high"] <= 1:
            raise ProviderError("Scorer did not return a probability from 0 to 1")
    return value


def _source_calls(clip: dict, recipe: dict, seed: int, annotation: dict | None) -> Iterator[Call | None]:
    if clip["voice"]["provider"] == "local":
        yield None
        return
    retakes = recipe.get("max_retakes", 0) if annotation is not None else 0
    for attempt in range(retakes + 1):
        yield tts_call(clip, seed=seed + attempt)


def _source_audio(
    clip: dict, recipe: dict, seed: int, cache: Cache, budget: Budget, annotation: dict | None,
) -> tuple[bytes, str | None]:
    transcript = None
    for call in _source_calls(clip, recipe, seed, annotation):
        if call is None:
            path = local_audio_path(Path(recipe["local_audio"]), local_clip_name(clip))
            data = path.read_bytes()
            if digest(data) != recipe["local_sha256"][clip["id"]]:
                raise SpendError("Local audio changed after confirmation")
        else:
            data = cache.get(call.key, lambda: synthesize(call, budget.request))
        require_out_of_study_babble(recipe.get("babble", []), set(), (digest(data),))
        if annotation is None:
            break
        transcript = _provider_score(annotation, clip, data, None, cache, budget, seed=seed)["transcript"]
        if heard_word_match(clip["text"]["text"], transcript):
            break
    return data, transcript


def _mix_variant(
    variant: dict, sources: dict, clips: dict, seed: int, cache: Cache, references: dict, babble: list[Stem],
) -> tuple[Audio, bytes, dict | None]:
    clip_id = variant["source"]
    data, _ = sources[clip_id]
    target = read_wav(data, speaker_of(clips[clip_id]))
    transform = variant.get("transform")
    if transform is None:
        return target, data, None
    if transform["type"] == "recording":
        group = (speaker_of(clips[clip_id]), language_of(clips[clip_id]))
        reference = references[group]
        take_seed = int(digest(canonical_bytes([seed, group]))[:16], 16)
        waveform, metadata = render_cached(
            cache, [Stem(target, source_sha256=digest(data))], transform["config"], take_seed,
            reference=[reference], babble=babble,
        )
        return read_wav(waveform, target.target_speaker), waveform, metadata
    transform_seed = seed
    if transform["type"] == "noise":
        speakers = target.speaker_ids
        transform_seed = (seed + int(variant["id"][:16], 16)) % 2**64
        settings = transform

        def compute() -> bytes:
            return encode_wav(noise(target, transform["snr_db"], transform_seed))
    else:
        other_id = variant["other"]
        other_bytes = sources[other_id][0]
        other = read_wav(other_bytes, speaker_of(clips[other_id]))
        speakers = target.speaker_ids + other.speaker_ids
        settings = transform | {"other_sha256": digest(other_bytes)}

        def compute() -> bytes:
            if other.rate == target.rate:
                nearby = other
            else:
                divisor = gcd(other.rate, target.rate)
                samples = resample_poly(other.samples, target.rate // divisor, other.rate // divisor)
                nearby = Audio(samples, target.rate, other.speaker_ids, other.target_speaker)
            return encode_wav(overlap(target, nearby, transform["snr_db"]))
    key = request_key(
        stage="audio_transform", input_bytes=data, transforms=settings, seed=transform_seed, adapter_version="audio-1",
    )
    waveform = cache.get(key, compute)
    mixed = read_wav(waveform, target.target_speaker)
    return Audio(mixed.samples, mixed.rate, speakers, target.target_speaker), waveform, None


def _features(
    name: str, compute: Callable, revision: str, data: bytes, transform: dict | None,
    seed: int, cache: Cache,
) -> dict:
    key = request_key(
        stage=name, input_bytes=data, transforms=transform, seed=seed, extractor_revision=revision,
    )
    return json.loads(cache.get(key, lambda: canonical_bytes(compute())))


def _run(plan: dict, cache_root: Path, transport: Callable) -> dict:
    recipe = plan["recipe"]
    budget = Budget(plan, transport)
    cache = Cache(cache_root, offline=plan["offline"])
    # Derived results use only known local inputs and may be rebuilt offline.
    derived = Cache(cache_root / "derived")
    seed = recipe.get("seed", 0)
    clips = {clip["id"]: clip for clip in plan["clips"]}
    scorers = {scorer["type"]: scorer for scorer in recipe.get("scorers", [])}
    annotation = scorers.get("annotated_verbatim")
    enabled = {variant["id"]: variant["score_enabled"] for variant in plan["variants"]}
    babble_records = recipe.get("babble", [])
    annotations = {clip_id: annotation if enabled[clip_id] else None for clip_id in clips}
    check_cached_babble(cache, (
        call for clip_id, clip in clips.items()
        for call in _source_calls(clip, recipe, seed, annotations[clip_id])
    ), babble_records)
    babble = [load_stem(record) for record in babble_records]
    sources = {
        clip_id: _source_audio(clip, recipe, seed, cache, budget, annotations[clip_id])
        for clip_id, clip in clips.items()
    }
    references = {}
    if any(variant.get("transform", {}).get("type") == "recording" for variant in plan["variants"]):
        for clip_id, (data, _) in sources.items():
            clip = clips[clip_id]
            group = (speaker_of(clip), language_of(clip))
            audio = read_wav(data, group[0])
            previous = references.get(group)
            if previous is None or rms(audio.samples) > rms(previous.audio.samples):
                references[group] = Stem(audio, source_sha256=digest(data))
    rows = []
    audio_files = {}
    extras = {
        "parselmouth": (parselmouth_features, "praat-1"),
        "opensmile": (opensmile_features, "egemaps-v02-1"),
        "wav2vec2": (wav2vec2_features, WAV2VEC2_REVISION),
    }
    for variant in plan["variants"]:
        clip = clips[variant["source"]]
        audio, data, recording = _mix_variant(variant, sources, clips, seed, derived, references, babble)
        transform = variant.get("transform")
        transcript = sources[clip["id"]][1] if transform is None else None
        eligible_scorers = scorers if variant["score_enabled"] else {}
        if transform is not None and "annotated_verbatim" in eligible_scorers:
            transcript = _provider_score(annotation, clip, data, transform, cache, budget, seed=seed)["transcript"]
        outcomes = {}
        for kind, scorer in eligible_scorers.items():
            if kind == "annotated_verbatim":
                continue
            if kind == "decision":
                for label, text in [("plain", strip_marks(transcript)), ("annotated", transcript)]:
                    metadata = {"audio_transform": transform, "transcript_variant": label}
                    outcomes[f"decision_{label}"] = _provider_score(
                        scorer, clip, data, metadata, cache, budget, seed=seed, transcript=text,
                    )
            else:
                outcomes[kind] = _provider_score(scorer, clip, data, transform, cache, budget, seed=seed)
        audio_hash = digest(data)
        relative_audio = f"audio/{audio_hash}.wav"
        audio_files[relative_audio] = data
        text = clip["text"]
        clean_transcript = sources[clip["id"]][1]
        verified = heard_word_match(text["text"], clean_transcript) if clean_transcript is not None else None
        observed_match = heard_word_match(text["text"], transcript) if transcript is not None else None
        lexicon_text = strip_marks(transcript) if transcript else text["text"]
        optional = {}
        for name in recipe.get("extractors", []):
            extractor, revision = extras[name]
            optional[name] = _features(name, lambda: extractor(audio), revision, data, transform, seed, derived)
        rows.append({
            "id": variant["id"], "audio": relative_audio, "audio_sha256": audio_hash,
            "text_id": text["id"], "text": text["text"], "topic": text["topic"],
            "engine": clip["voice"]["provider"], "voice_id": clip["voice"]["voice_id"],
            "model": clip["voice"]["model"], "language": language_of(clip),
            "delivery": clip["delivery"]["id"], "direction": clip["delivery"]["direction"],
            "level": clip["delivery"].get("level"), "expected": clip["expected"],
            "condition": variant["condition"], "recording": recording, "speaker_ids": audio.speaker_ids,
            "target_speaker": audio.target_speaker, "scores": outcomes,
            "transcript": transcript, "heard_word_match": verified,
            "degraded_transcript_word_match": observed_match if transform else None,
            "control": text.get("control", False),
            "acoustics": _features("core_acoustics", lambda: core_acoustics(audio), "3", data, transform, seed, derived),
            "lexicon": _features("proxy_lexicon", lambda: proxy_lexicon(lexicon_text), "1", lexicon_text.encode(), None, seed, derived),
            "optional_features": optional,
        })
    manifest = {
        "schema_version": 1, "study": recipe["name"], "question": recipe["question"],
        "seed": seed, "plan_hash": plan["plan_hash"],
        "labels": {"delivery": "requested delivery", "accent": "requested accent"},
        "paid_calls": plan["max_paid_calls"] - budget.remaining,
        "clips": rows,
    }
    out = Path(recipe["output"]["dir"])
    for path in recipe["input_paths"]:
        for relative in audio_files:
            require_distinct(Path(path), out / relative)
    for relative, data in audio_files.items():
        write_bytes(out / relative, data)
    write_bytes(out / "manifest.json", canonical_bytes(manifest) + b"\n")
    return manifest
