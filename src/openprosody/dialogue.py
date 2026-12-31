"""Build a budgeted multi-speaker scene on a single sample timeline."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from .audio import read_wav
from .audio.recording import RATE, Stem, load_stem, render_cached, resolve_recording, resample
from .cache import Cache, canonical_bytes, digest, write_bytes
from .providers import provider_identity, resolve_identity
from .schema import (
    SchemaError, _records, _required_text, check_keys, require_distinct,
    require_out_of_study_babble, resolve_audio_assets, validate_audio_assets, validate_provider_reference,
)
from .tts import check_cached_babble, local_audio_path, synthesize, tts_call


ASSETS = ("dialogue.wav", "dialogue_manifest.json", "turns.csv", "diarization.rttm")


def validate_dialogue(recipe: dict) -> dict:
    check_keys(recipe, "kind schema_version name question participants turns seed recording output "
               "local_audio babble impulses max_retries", "dialogue")
    if recipe.get("schema_version") != 1 or recipe.get("kind") != "dialogue":
        raise SchemaError("Dialogue needs kind dialogue and schema_version 1")
    _required_text(recipe, ("name", "question"), "Dialogue")
    participants = _records(recipe.get("participants"), "participants")
    speakers = set()
    for item in participants:
        check_keys(item, "speaker_id role provider model voice_id language distance_m profile_id plugin_id response_format", "participant")
        _required_text(item, ("speaker_id", "role", "provider", "model", "voice_id", "language"), "Participant")
        if item["speaker_id"] in speakers or any(character.isspace() for character in item["speaker_id"]):
            raise SchemaError("Participant IDs must be unique and contain no spaces")
        if item["provider"] not in ("gemini", "elevenlabs", "local", "openai_compat", "plugin"):
            raise SchemaError("Unknown dialogue TTS provider")
        validate_provider_reference(item)
        if "distance_m" in item and (type(item["distance_m"]) not in (int, float) or not 0 < item["distance_m"] < float("inf")):
            raise SchemaError("Participant distance_m must be finite and positive")
        speakers.add(item["speaker_id"])
    turns = _records(recipe.get("turns"), "turns")
    turn_ids = set()
    for index, item in enumerate(turns):
        check_keys(item, "turn_id speaker_id text direction pause_ms overlap_ms topic", "turn")
        _required_text(item, ("turn_id", "speaker_id", "text", "direction"), "Turn")
        if item["turn_id"] in turn_ids or item["speaker_id"] not in speakers:
            raise SchemaError("Duplicate turn ID or unknown speaker")
        for field in ("pause_ms", "overlap_ms"):
            value = item.get(field, 0)
            if type(value) is not int or value < 0:
                raise SchemaError(f"{field} must be a non-negative integer")
        if item.get("overlap_ms") and (not index or item.get("pause_ms")):
            raise SchemaError("An overlap needs a previous turn and cannot include a pause")
        turn_ids.add(item["turn_id"])
    output = recipe.get("output")
    if not isinstance(output, dict):
        raise SchemaError("Dialogue needs an output directory")
    check_keys(output, "dir", "output")
    _required_text(output, ("dir",), "Output")
    retries = recipe.get("max_retries", 0)
    if type(retries) is not int or retries < 0 or type(recipe.get("seed", 0)) is not int:
        raise SchemaError("Invalid seed or retry count")
    resolve_recording(recipe.get("recording", "studio"))
    for kind in ("babble", "impulses"):
        validate_audio_assets(recipe.get(kind, []), kind)
    require_out_of_study_babble(recipe.get("babble", []), speakers | {item["voice_id"] for item in participants})
    return recipe


def _speaker_map(recipe: dict) -> dict:
    return {speaker["speaker_id"]: speaker for speaker in recipe["participants"]}


def turn_spec(turn: dict, speaker: dict) -> dict:
    return {
        "text": {"text": turn["text"], "language": speaker["language"]},
        "voice": speaker,
        "delivery": {"direction": turn["direction"]},
    }


def resolve_dialogue(source: Path, recipe: dict, *, output: Path | None, offline: bool, score_local: bool, recipe_sha256: str) -> dict:
    recipe = validate_dialogue(recipe)
    out = (output or source.parent / recipe["output"]["dir"]).resolve()
    protected = [out, *(out / name for name in ASSETS)]
    for path in protected:
        require_distinct(source, path)
    if out.exists() and not out.is_dir():
        raise SchemaError("Dialogue output must be a directory")
    speakers = _speaker_map(recipe)
    for speaker in speakers.values():
        if speaker["provider"] in ("openai_compat", "plugin"):
            speaker["_identity"] = resolve_identity(speaker, "tts")
    local_wavs = {}
    calls = []
    for index, turn in enumerate(recipe["turns"]):
        speaker = speakers[turn["speaker_id"]]
        if speaker["provider"] == "local":
            _required_text(recipe, ("local_audio",), "Dialogue")
            folder = (source.parent / recipe["local_audio"]).resolve()
            require_distinct(folder, out)
            path = local_audio_path(folder, turn["turn_id"]).resolve()
            for target in protected:
                require_distinct(path, target)
            local_wavs[turn["turn_id"]] = {"path": str(path), "sha256": digest(path.read_bytes())}
        else:
            calls.append({"stage": "tts", "provider": speaker["provider"], "clip": turn["turn_id"]})
    assets = {
        kind: resolve_audio_assets(recipe.get(kind, []), source.parent, protected)
        for kind in ("babble", "impulses")
    }
    require_out_of_study_babble(assets["babble"], set(), (record["sha256"] for record in local_wavs.values()))
    retries = recipe.get("max_retries", 0)
    plan = {
        "kind": "dialogue", "recipe": recipe | {"output": {"dir": str(out)}},
        "recipe_sha256": recipe_sha256, "offline": offline, "score_local": score_local,
        "recording": resolve_recording(recipe.get("recording", "studio")),
        "planned_calls": calls, "local_wavs": local_wavs, "assets": assets,
        "provider_identities": {
            p: provider_identity(p) for p in sorted(
                {speaker["provider"] for speaker in speakers.values()} - {"openai_compat", "plugin"}
            )
        },
        "variants": recipe["turns"], "planned_retake_calls": 0, "max_retakes_per_clip": 0,
        "max_retries_per_call": retries, "max_paid_calls": 0 if offline else len(calls) * (1 + retries),
    }
    return {"plan_hash": digest(canonical_bytes(plan)), **plan}


def _read_frozen(record: dict) -> bytes:
    data = Path(record["path"]).read_bytes()
    if digest(data) != record["sha256"]:
        raise ValueError("Local dialogue audio changed after confirmation")
    return data


def execute_dialogue(plan: dict, cache_root: Path, transport) -> dict:
    from .workflow import Budget

    recipe = plan["recipe"]
    budget = Budget(plan, transport)
    cache = Cache(cache_root, offline=plan["offline"])
    seed = recipe.get("seed", 0)
    speakers = _speaker_map(recipe)
    out = Path(recipe["output"]["dir"])
    rows, stems = [], []
    previous_start = previous_end = 0
    assets = {kind: [load_stem(record) for record in records] for kind, records in plan["assets"].items()}
    calls = {
        turn["turn_id"]: tts_call(turn_spec(turn, speakers[turn["speaker_id"]]), seed=seed + index)
        for index, turn in enumerate(recipe["turns"]) if turn["turn_id"] not in plan["local_wavs"]
    }
    check_cached_babble(cache, calls.values(), plan["assets"]["babble"])
    for turn in recipe["turns"]:
        speaker = speakers[turn["speaker_id"]]
        call = calls.get(turn["turn_id"])
        if call is None:
            data = _read_frozen(plan["local_wavs"][turn["turn_id"]])
        else:
            data = cache.get(call.key, lambda: synthesize(call, budget.request))
        require_out_of_study_babble(plan["assets"]["babble"], set(), (digest(data),))
        audio = read_wav(data, turn["speaker_id"])
        samples = resample(audio.samples, audio.rate)
        start = previous_end + 24 * (turn.get("pause_ms", 0) - turn.get("overlap_ms", 0))
        if start < previous_start:
            raise SchemaError("Turn overlap exceeds the previous turn duration")
        end = start + len(samples)
        arrival = round(speaker.get("distance_m", plan["recording"]["distance_m"]) / 343 * RATE)
        stems.append(Stem(audio, start, speaker.get("distance_m"), digest(data)))
        rows.append({
            "turn_id": turn["turn_id"], "speaker_id": turn["speaker_id"], "role": speaker["role"],
            "text": turn["text"], "language": speaker["language"], "direction": turn["direction"],
            "start_sample": start + arrival, "end_sample": end + arrival,
            "dry_sha256": digest(data),
        })
        previous_start, previous_end = start, max(previous_end, end)

    def overlapping_speakers(row: dict) -> list[str]:
        return list(dict.fromkeys([row["speaker_id"]] + [
            other["speaker_id"] for other in rows
            if other["start_sample"] < row["end_sample"] and other["end_sample"] > row["start_sample"]
        ]))

    for row in rows:
        row["target_speaker"] = row["speaker_id"]
        row["speaker_ids"] = overlapping_speakers(row)
    waveform, recording = render_cached(Cache(cache_root / "derived"), stems, plan["recording"], seed, **assets)
    scene = {
        "schema_version": 1, "kind": "dialogue", "study": recipe["name"], "question": recipe["question"],
        "sample_rate": RATE, "plan_hash": plan["plan_hash"], "audio": "dialogue.wav",
        "audio_sha256": digest(waveform), "recording": recording, "turns": rows,
        "paid_calls": plan["max_paid_calls"] - budget.remaining,
    }
    table = io.StringIO(newline="")
    fields = ["turn_id", "speaker_id", "start_sample", "end_sample", "text"]
    writer = csv.DictWriter(table, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    rttm = "".join(
        f"SPEAKER dialogue 1 {row['start_sample'] / RATE:.9f} "
        f"{(row['end_sample'] - row['start_sample']) / RATE:.9f} <NA> <NA> {row['speaker_id']} <NA> <NA>\n"
        for row in rows
    )
    write_bytes(out / "dialogue.wav", waveform)
    write_bytes(out / "turns.csv", table.getvalue().encode())
    write_bytes(out / "diarization.rttm", rttm.encode())
    write_bytes(out / "dialogue_manifest.json", canonical_bytes(scene) + b"\n")
    return scene
