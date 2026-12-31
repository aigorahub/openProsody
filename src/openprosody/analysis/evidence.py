"""Validate model-selected transcript spans against original words."""

from __future__ import annotations

import json
import logging
from dataclasses import replace

from ..cache import Cache, canonical_bytes
from ..schema import load_prompt
from ..scorers import score, scoring_call
from .tokens import numbered_words, parse, render, span, words


LOG = logging.getLogger(__name__)


def validate_findings(segments: list[dict], findings: list[dict]) -> list[dict]:
    by_id = {segment["segment_id"]: segment for segment in segments}
    if len(by_id) != len(segments):
        raise ValueError("Transcript has duplicate segment IDs")
    verified = []
    for index, item in enumerate(findings):
        try:
            if not isinstance(item, dict) or not isinstance(item.get("segment_id"), str):
                raise ValueError("missing segment reference")
            segment = by_id.get(item["segment_id"])
            if segment is None:
                raise ValueError("unknown segment")
            selected = span(parse(segment["text"]), item.get("start_token"), item.get("end_token"))
            plain = render(selected, "plain")
            quote = item.get("quote")
            if not isinstance(quote, str) or not words(quote) or words(quote) != words(plain):
                raise ValueError("quote does not match token offsets")
            if not isinstance(item.get("insight"), str) or not item["insight"].strip():
                raise ValueError("missing insight")
        except ValueError as error:
            LOG.warning("Skipped evidence finding %d: %s", index + 1, error)
            continue
        verified.append(item | {"quote": plain, "annotated": render(selected, "all_marks")})
    return verified


def evidence_call(segments: list[dict], model: str):
    numbered = [
        {"segment_id": item["segment_id"], "speaker": item.get("speaker"), "annotated": item["text"],
         "words": numbered_words(item["text"])}
        for item in segments
    ]
    return scoring_call(
        {"type": "evidence", "model": model, "definition": load_prompt("qualitative_evidence")},
        topic="qualitative evidence", transcript=json.dumps(numbered, ensure_ascii=False),
        transforms={"evidence_revision": "3"},
    )


def extract(segments: list[dict], cache: Cache, transport, *, model="gemini-4-carbon") -> dict:
    call = evidence_call(segments, model)

    def compute():
        envelope = {"type": "OBJECT", "properties": {"findings": {"type": "ARRAY"}}, "required": ["findings"]}
        data = score(replace(call, response_schema=envelope), transport)
        candidates = json.loads(data)["findings"]
        findings = validate_findings(segments, candidates)
        return canonical_bytes({"findings": findings, "dropped_findings_count": len(candidates) - len(findings)})

    return json.loads(cache.get(call.key, compute))
