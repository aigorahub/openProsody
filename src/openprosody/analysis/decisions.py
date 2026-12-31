"""Closed-set voice tags, calibration, and ordered soft-rating export."""

from __future__ import annotations

import base64
import csv
import io
import json
import math
from pathlib import Path

import numpy as np
from scipy.optimize import minimize_scalar

from ..cache import Cache, canonical_bytes, write_bytes
from ..providers import GEMINI_ROOT, ProviderError, make_call, resolve_identity
from .tokens import views


ARMS = {"audio_direct": None, "plain_transcript": "plain",
        "heard_marks_transcript": "heard_marks_only", "annotated_transcript": "all_marks"}
MODEL = "gemini-decision-2"


def normalize(values: list[float]) -> tuple[list[float], float]:
    try:
        if not values or any(
            type(value) not in (int, float) or not math.isfinite(value) or value < 0 for value in values
        ):
            raise ValueError("PMF weights must be finite and non-negative")
        mass = math.fsum(values)
    except OverflowError:
        raise ValueError("PMF must have positive finite mass") from None
    if not math.isfinite(mass) or mass <= 0:
        raise ValueError("PMF must have positive finite mass")
    probabilities = [value / mass for value in values]
    if not math.isclose(math.fsum(probabilities), 1.0, abs_tol=1e-12, rel_tol=0):
        raise ValueError("Normalized PMF did not sum to one")
    return probabilities, mass


def validate_rubric(questions: dict) -> dict:
    if not isinstance(questions, dict) or not questions:
        raise ValueError("Decision questions must be a non-empty mapping")
    wire = {}
    for name, question in questions.items():
        if not isinstance(name, str) or not name or not isinstance(question, dict):
            raise ValueError("Question IDs and definitions must be valid")
        kind = question.get("type")
        instruction = question.get("instructions")
        if kind not in ("yes_no", "choice", "score") or not isinstance(instruction, str) or not instruction.strip():
            raise ValueError("Decision questions need a type and instruction")
        if set(question) - {"type", "instructions", "criteria"}:
            raise ValueError("Unknown decision question field")
        criteria = question.get("criteria")
        item = {"type": "noul" if kind == "yes_no" else kind, "instructions": instruction}
        if kind == "score" and (not isinstance(criteria, list) or len(criteria) < 2
                                or not all(isinstance(value, str) and value.strip() for value in criteria)):
            raise ValueError("Score questions require descriptions for an ordered scale")
        if kind == "choice" and (not isinstance(criteria, dict) or len(criteria) < 2 or not all(
            isinstance(key, str) and key and isinstance(value, str) for key, value in criteria.items()
        )):
            raise ValueError("Choice questions require labeled options")
        if kind == "yes_no" and criteria is not None and (
            not isinstance(criteria, dict) or set(criteria) != {"true_description", "false_description"}
            or not all(isinstance(value, str) and value for value in criteria.values())
        ):
            raise ValueError("Yes/no criteria require true and false descriptions")
        if criteria is not None:
            item["criteria"] = criteria
        wire[name] = item
    return wire


def decision_call(questions: dict, arm: str, *, audio: bytes | None = None, transcript: str | None = None,
                  mime="audio/wav", model=MODEL, provider="gemini", profile: dict | None = None):
    if arm not in ARMS:
        raise ValueError("Unknown decision input arm")
    wire = validate_rubric(questions)
    if arm == "audio_direct":
        if not audio:
            raise ValueError("Audio-direct decisions require audio")
        source = audio
        blocks = [{"type": "audio", "data": base64.b64encode(audio).decode(), "mime_type": mime}]
    else:
        if not isinstance(transcript, str) or not transcript.strip():
            raise ValueError("Transcript decisions require spoken text")
        source = views(transcript)[ARMS[arm]].encode()
        blocks = [{"type": "text", "text": source.decode()}]
    if provider == "gemini":
        return make_call(
            f"decision/{arm}", provider, GEMINI_ROOT + "/decisions",
            {"model": model, "input": blocks, "questions": wire},
            model_id=model, criteria=wire, input_bytes=source, transforms={"decision_revision": "2"},
        )
    if provider not in ("openai_compat", "plugin") or profile is None:
        raise ValueError("Open decisions require a registered profile")
    capability = "chat_audio" if arm == "audio_direct" else "chat_text"
    primary = profile.get("_identities", {}).get(capability) or resolve_identity(profile, capability)
    identity = profile.get("_identities", {}).get("decision_pmf") or resolve_identity(profile, "decision_pmf")
    if primary != identity:
        raise ValueError("Open decision profile does not match its audio or text capability")
    instruction = (
        "Return a JSON object named answers. For each question give probabilities as a labeled object. "
        "For yes/no use no and yes. For score use the zero-based positions in the criteria list. "
        "For choice use its option keys. Questions: " + json.dumps(wire, ensure_ascii=False)
    )
    content = [{"type": "text", "text": instruction}]
    if arm == "audio_direct":
        if mime != "audio/wav":
            raise ValueError("Registered audio decisions require WAV")
        content.append({"type": "input_audio", "input_audio": {"data": blocks[0]["data"], "format": "wav"}})
    else:
        content.append(blocks[0])
    url = identity["endpoint"] + "/chat/completions" if provider == "openai_compat" else "plugin:decision"
    return make_call(
        f"decision/{arm}", provider, url,
        {"model": model, "messages": [{"role": "user", "content": content}], "temperature": 0},
        identity=identity, capability=capability, model_id=model, criteria=wire, input_bytes=source, transforms={"decision_revision": "2"},
    )


def _open_weights(answer: dict) -> dict:
    if "probabilities" in answer:
        return answer["probabilities"]
    logprobs = answer["logprobs"]
    if not isinstance(logprobs, dict) or not logprobs or any(
        type(value) not in (int, float) or not math.isfinite(value) for value in logprobs.values()
    ):
        raise ValueError("Open decision label log probabilities must be finite")
    try:
        return {label: math.exp(value) for label, value in logprobs.items()}
    except OverflowError:
        raise ValueError("Open decision label probability overflows") from None


def parse_answers(payload: dict, questions: dict, *, open_model=False) -> dict:
    results = {}
    for name, question in questions.items():
        answer = payload["answers"][name]
        kind = question["type"]
        if not isinstance(answer, dict) or not open_model and answer.get("type") != (
            "noul" if kind == "yes_no" else kind
        ):
            raise ValueError("Decision returned the wrong answer type")
        if kind == "yes_no":
            expected = labels = ["no", "yes"]
            if not open_model:
                probability = answer["noul"]
                if type(probability) not in (int, float) or not 0 <= probability <= 1:
                    raise ValueError("Invalid yes probability")
                weights = {"no": 1 - probability, "yes": probability}
            else:
                weights = _open_weights(answer)
        elif kind == "choice":
            expected = labels = list(question["criteria"])
            weights = _open_weights(answer) if open_model else answer["probabilities"]
        else:
            expected = [str(i) for i in range(len(question["criteria"]))]
            labels = list(range(1, len(expected) + 1))
            weights = _open_weights(answer) if open_model else answer["probabilities"]
        if not isinstance(weights, dict) or set(weights) - set(expected):
            raise ValueError("Unknown decision levels")
        missing = [label for key, label in zip(expected, labels, strict=True) if key not in weights]
        if missing and not open_model:
            raise ValueError("Decision response omitted a required level")
        raw = [weights.get(key, 0.0) for key in expected]
        probabilities, mass = normalize(raw)
        results[name] = {
            "question_id": name, "type": kind, "levels": labels, "raw_pmf": raw, "pmf": probabilities,
            "pre_normalization_sum": mass, "missing_levels": missing, "calibration_status": "raw",
            "confidence": answer.get("confidence"),
        }
    return results


def decisions(
    questions: dict, arm: str, cache: Cache, transport, *, audio=None, transcript=None, mime="audio/wav",
    model=MODEL, provider="gemini", profile=None,
) -> dict:
    call = decision_call(
        questions, arm, audio=audio, transcript=transcript, mime=mime,
        model=model, provider=provider, profile=profile,
    )

    def compute():
        _, body = transport(call)
        try:
            value = json.loads(body)
            if provider == "openai_compat":
                value = json.loads(value["choices"][0]["message"]["content"])
            results = parse_answers(value, questions, open_model=provider != "gemini")
            return canonical_bytes(results)
        except (KeyError, IndexError, TypeError, ValueError, OverflowError) as error:
            raise ProviderError(f"Invalid decision response: {error}") from None

    return json.loads(cache.get(call.key, compute))


def _temperature(matrix: np.ndarray, value: float) -> np.ndarray:
    logits = np.log(np.clip(matrix, 1e-15, 1)) / value
    exp = np.exp(logits - np.max(logits, axis=1, keepdims=True))
    return exp / np.sum(exp, axis=1, keepdims=True)


def speaker_ids(row: dict) -> tuple[str, ...]:
    members = row.get("speaker_ids", [])
    if not isinstance(members, list) or any(not isinstance(value, str) or not value for value in members):
        raise ValueError("Speaker IDs must be non-empty strings")
    primary = row.get("speaker_id")
    if primary is not None:
        if not isinstance(primary, str) or not primary:
            raise ValueError("Speaker IDs must be non-empty strings")
        members = [primary, *members]
    if not members:
        raise ValueError("Each row must identify its constituent speakers")
    return tuple(dict.fromkeys(members))


def _calibration_arrays(rows, classes=None):
    if not rows:
        raise ValueError("Calibration and evaluation splits must both have labels")
    pmfs = np.array([normalize(row["pmf"])[0] for row in rows], dtype=float)
    labels = np.array([row["observed_index"] for row in rows])
    if (pmfs.ndim != 2 or pmfs.shape[1] < 2 or classes is not None and pmfs.shape[1] != classes
            or labels.dtype.kind not in ("i", "u") or (labels < 0).any() or (labels >= pmfs.shape[1]).any()):
        raise ValueError("Calibration rows need a shared ordered scale, speaker ID, and label index")
    return pmfs, labels


def _loss(matrix, labels):
    return float(-np.log(np.clip(matrix[np.arange(len(labels)), labels], 1e-15, 1)).mean())


def _metrics(matrix, labels):
    one_hot = np.eye(matrix.shape[1])[labels]
    return {"brier": float(np.mean(np.sum((matrix - one_hot) ** 2, axis=1))), "log_loss": _loss(matrix, labels)}


def calibrate(fit_rows: list[dict], test_rows: list[dict], *, classes=None) -> dict:
    fit, labels = _calibration_arrays(fit_rows, classes)
    test, targets = _calibration_arrays(test_rows, fit.shape[1])
    fit_speakers = {speaker for row in fit_rows for speaker in speaker_ids(row)}
    test_speakers = {speaker for row in test_rows for speaker in speaker_ids(row)}
    if fit_speakers & test_speakers:
        raise ValueError("Calibration and evaluation speakers must be disjoint")
    optimum = minimize_scalar(lambda value: _loss(_temperature(fit, value), labels),
                              bounds=(0.1, 20), method="bounded")
    if not optimum.success:
        raise ValueError("Calibration did not converge")
    value = float(optimum.x)
    return {
        "method": "temperature", "temperature": value, "held_out_n": len(targets),
        "raw": _metrics(test, targets), "calibrated": _metrics(_temperature(test, value), targets),
    }


def calibrated_pmf(values: list[float], calibration: dict) -> list[float]:
    pmf, _ = normalize(values)
    return _temperature(np.array([pmf]), calibration["temperature"])[0].tolist()


def export_soft_pmfs(rows: list[dict], path: Path) -> Path:
    if not rows:
        raise ValueError("soft_pmfs export requires at least one ordered score")
    question_id = rows[0].get("question_id")
    scale_length = len(rows[0]["levels"])
    if not isinstance(question_id, str) or not question_id or scale_length < 2:
        raise ValueError("soft_pmfs export requires a question ID and an ordered scale")
    records, audit = [], []
    for row in rows:
        if row.get("question_id") != question_id:
            raise ValueError("Export a single explicit question_id per soft_pmfs file")
        if row["type"] != "score" or row["levels"] != list(range(1, scale_length + 1)):
            raise ValueError("soft_pmfs export needs an ordered score on a matching scale")
        weight = row.get("weight", 1.0)
        if type(weight) not in (int, float) or not math.isfinite(weight) or weight < 0 or not row.get("product"):
            raise ValueError("Invalid soft_pmfs product or weight")
        values = row.get("calibrated_pmf", row["pmf"])
        if len(values) != scale_length or len(row["pmf"]) != scale_length:
            raise ValueError("soft_pmfs export requires a uniform scale length")
        probabilities, mass = normalize(values)
        record = {"product": row["product"], "probs": probabilities, "weight": weight}
        if row.get("subject_id") is not None:
            record["subject_id"] = row["subject_id"]
        records.append(record)
        audit.append({
            "product": row["product"], "question_id": question_id, "pre_normalization_sum": row.get("pre_normalization_sum", mass),
            "missing_levels": row.get("missing_levels", []),
        })
    if path.suffix.lower() == ".csv":
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=("product", "probs", "weight", "subject_id"), lineterminator="\n")
        writer.writeheader()
        writer.writerows(record | {"probs": json.dumps(record["probs"])} for record in records)
        data = buffer.getvalue().encode()
    else:
        data = canonical_bytes(records) + b"\n"
    metadata = path.with_suffix(path.suffix + ".audit.json")
    write_bytes(path, data)
    write_bytes(metadata, canonical_bytes({
        "question_id": question_id, "rows": audit, "note": "Compare against a human-only fit with weight = 0.",
    }) + b"\n")
    return metadata
