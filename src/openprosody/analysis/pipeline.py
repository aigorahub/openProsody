"""Bind standalone analysis to exact inputs and a confirmed request count."""

from __future__ import annotations

import json
from pathlib import Path

from ..audio import Audio, encode_wav, read_wav
from ..cache import Cache, canonical_bytes, digest, write_bytes
from ..providers import provider_identity, resolve_identity
from ..schema import load_prompt, require_distinct, yaml_mapping
from ..workflow import Budget, SpendError
from .decisions import ARMS, MODEL, calibrate, calibrated_pmf, decisions, export_soft_pmfs, speaker_ids, validate_rubric
from .evidence import extract
from .transcript import transcribe, windows


def _record(path: Path, targets: list[Path]) -> dict:
    path = path.resolve()
    for target in targets:
        require_distinct(path, target)
    return {"path": str(path), "sha256": digest(path.read_bytes())}


def _read(record: dict) -> bytes:
    data = Path(record["path"]).read_bytes()
    if digest(data) != record["sha256"]:
        raise SpendError("Analysis input changed after confirmation")
    return data


def _transcript(data: bytes) -> str:
    try:
        parsed = json.loads(data)
    except json.JSONDecodeError:
        return data.decode()
    if not isinstance(parsed, dict) or not isinstance(parsed.get("segments"), list):
        raise ValueError("Transcript JSON needs a segments array")
    return " ".join(segment["text"] for segment in parsed["segments"])


def resolve_analysis(
    mode: str, source: Path, output: Path, *, offline=False, retries=0,
    transcript=None, rubric=None, profile=None, model=None, calibration=None, soft_pmfs=None, product=None, turns=None, question_id=None,
) -> dict:
    if mode not in ("transcript", "evidence", "decisions") or type(retries) is not int or retries < 0:
        raise ValueError("Invalid analysis mode or retry cap")
    if profile and mode != "decisions":
        raise ValueError("An open-model profile is available for decisions")
    if mode != "decisions" and any(option is not None for option in (transcript, rubric, calibration, soft_pmfs, product, turns, question_id)):
        raise ValueError("Transcript, rubric, calibration and export options are for decisions")
    if question_id is not None and soft_pmfs is None:
        raise ValueError("A question ID is only used with soft_pmfs export")
    targets = [output]
    if soft_pmfs is not None:
        if not product:
            raise ValueError("A product ID is required for ordered soft_pmfs export")
        targets += [soft_pmfs, soft_pmfs.with_suffix(soft_pmfs.suffix + ".audit.json")]
        require_distinct(output, targets[1])
        require_distinct(output, targets[2])
        require_distinct(targets[1], targets[2])
    inputs = {"source": _record(source, targets)}
    for key, path in {"transcript": transcript, "rubric": rubric, "calibration": calibration, "turns": turns}.items():
        if path is not None:
            inputs[key] = _record(path, targets)
    arms = list(ARMS if transcript else ("audio_direct",)) if mode == "decisions" else []
    questions, fits = None, []
    items = []
    if mode == "decisions":
        if profile and not model:
            raise ValueError("A registered open-model profile requires an explicit model")
        questions = yaml_mapping(_read(inputs["rubric"]).decode(), "decision questions") if rubric else load_prompt("decision_rubric")["questions"]
        validate_rubric(questions)
        if soft_pmfs:
            ordered = [name for name, question in questions.items() if question["type"] == "score"]
            if question_id is None and len(ordered) == 1:
                question_id = ordered[0]
            if question_id not in ordered:
                raise ValueError("Select one ordered rubric question with --question-id for soft_pmfs export")
        if calibration:
            labeled = json.loads(_read(inputs["calibration"]))
            if not isinstance(labeled, dict):
                raise ValueError("Calibration JSON must be an object keyed by analysis arm")
            for arm, rubric_splits in labeled.items():
                if arm not in arms:
                    raise ValueError(f"Unknown or unused calibration arm: {arm}")
                if not isinstance(rubric_splits, dict):
                    raise ValueError("Each calibration arm must be an object keyed by question")
                for identifier, split in rubric_splits.items():
                    if identifier not in questions:
                        raise ValueError(f"Calibration question is absent from the rubric: {identifier}")
                    question = questions[identifier]
                    classes = 2 if question["type"] == "yes_no" else len(question["criteria"])
                    fits.append({"arm": arm, "question_id": identifier,
                                 "fit": calibrate(split["fit"], split["test"], classes=classes)})
        count = len(arms)
        if turns:
            audio_bytes = _read(inputs["source"])
            audio = read_wav(audio_bytes, "scene")
            scene = json.loads(_read(inputs["turns"]))
            if scene["audio_sha256"] != digest(audio_bytes) or scene["sample_rate"] != audio.rate:
                raise ValueError("Dialogue manifest does not match the scene WAV")
            segments = json.loads(_read(inputs["transcript"]))["segments"] if transcript else []
            for turn in scene["turns"]:
                start, end = turn["start_sample"], turn["end_sample"]
                if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(audio.samples):
                    raise ValueError("Turn sample bounds are outside the WAV")
                words = " ".join(
                    segment["text"] for segment in segments
                    if segment.get("speaker") == turn["speaker_id"]
                    and start <= segment["start_sample"] < end
                )
                items.append({
                    "turn_id": turn["turn_id"], "speaker_id": turn["speaker_id"], "speaker_ids": list(speaker_ids(turn)),
                    "start_sample": start, "end_sample": end, "transcript": words,
                })
            if not items or len({item["turn_id"] for item in items}) != len(items):
                raise ValueError("Dialogue manifest needs distinct turn IDs")
            count = sum(len(ARMS) if item["transcript"] else 1 for item in items)
    elif mode == "transcript":
        audio = read_wav(_read(inputs["source"]), "recording")
        count = len(windows(len(audio.samples), audio.rate))
    else:
        count = 1
    provider = {"provider": "gemini"} if not profile else {"provider": "openai_compat", "profile_id": profile}
    if profile:
        capabilities = {"chat_audio", "decision_pmf"}
        if transcript is not None:
            capabilities.add("chat_text")
        provider["_identities"] = {
            capability: resolve_identity(provider, capability) for capability in sorted(capabilities)
        }
    material = {
        "kind": "analysis", "mode": mode, "inputs": inputs, "output": str(output.resolve()),
        "provider": provider, "builtin_identity": provider_identity("gemini") if not profile else None,
        "model": model or (MODEL if mode == "decisions" else "gemini-4-carbon"),
        "questions": questions, "calibration_fits": fits, "question_id": question_id, "arms": arms, "turns": items, "offline": offline, "planned_requests": count,
        "max_retries_per_call": retries, "max_paid_calls": 0 if offline else count * (1 + retries),
        "soft_pmfs": str(soft_pmfs.resolve()) if soft_pmfs else None, "product": product,
    }
    return material | {"plan_hash": digest(canonical_bytes(material))}


def execute_analysis(plan: dict, cache_root: Path, transport) -> dict:
    source = _read(plan["inputs"]["source"])
    cache = Cache(cache_root, offline=plan["offline"])
    budget = Budget(plan, transport)
    mode = plan["mode"]
    model = plan["model"]
    if mode == "transcript":
        result = transcribe(source, cache, budget.request, model=model)
    elif mode == "evidence":
        segments = json.loads(source)["segments"]
        result = extract(segments, cache, budget.request, model=model)
    else:
        if "calibration" in plan["inputs"]:
            _read(plan["inputs"]["calibration"])
        if "turns" in plan["inputs"]:
            _read(plan["inputs"]["turns"])
        if "transcript" in plan["inputs"]:
            transcript_bytes = _read(plan["inputs"]["transcript"])
        if "rubric" in plan["inputs"]:
            _read(plan["inputs"]["rubric"])

        def tag(data, transcript):
            return {
                arm: decisions(
                    plan["questions"], arm, cache, budget.request, audio=data, transcript=transcript, model=model,
                    provider=plan["provider"]["provider"], profile=plan["provider"],
                )
                for arm in (ARMS if transcript else ("audio_direct",))
            }

        if plan["turns"]:
            audio = read_wav(source, "scene")
            rows = []
            for turn in plan["turns"]:
                waveform = Audio(audio.samples[turn["start_sample"]:turn["end_sample"]], audio.rate,
                                 tuple(turn["speaker_ids"]), turn["speaker_id"])
                rows.append(turn | {"arms": tag(encode_wav(waveform), turn["transcript"])})
            result = {"turns": rows}
        else:
            transcript = _transcript(transcript_bytes) if "transcript" in plan["inputs"] else None
            rows = [{"arms": tag(source, transcript)}]
            result = rows[0]
        for row in rows:
            for entry in plan["calibration_fits"]:
                tags = row["arms"].get(entry["arm"])
                if tags is None:
                    continue
                tag_data = tags[entry["question_id"]]
                fit = entry["fit"]
                tag_data["calibrated_pmf"] = calibrated_pmf(tag_data["pmf"], fit)
                tag_data["calibration_status"] = "calibrated"
                tag_data["calibration"] = fit
        if plan["soft_pmfs"]:
            ordered = [
                row["arms"]["audio_direct"][plan["question_id"]]
                | {"product": plan["product"], "subject_id": row.get("speaker_id")}
                for row in rows
            ]
            export_soft_pmfs(ordered, Path(plan["soft_pmfs"]))
    result["paid_calls"] = plan["max_paid_calls"] - budget.remaining
    write_bytes(Path(plan["output"]), canonical_bytes(result) + b"\n")
    return result
