import base64
import io
import json
import tempfile
import unittest
from collections import deque
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import MagicMock, patch

import numpy as np

from openprosody.audio import Audio, pcm_to_wav, rms
from openprosody.eval import evaluate, paired_inference
from openprosody.extractors import core_acoustics
from openprosody.providers import ProviderError, send
from openprosody.schema import SchemaError, clip_specs, load_pattern, resolved_plan, validate_recipe
from openprosody.scorers import score, scoring_call
from openprosody.tts import synthesize, tts_call
from openprosody.workflow import Budget


def envelope(*parts):
    return json.dumps({"candidates": [{"content": {"parts": parts}}]}).encode()


class WakeGuards(unittest.TestCase):
    def test_nonmutating_schema_and_plan(self):
        recipe = load_pattern("minimal_pairs")
        recipe["texts"][0]["liking_score"] = 3
        recipe["liking_score_cutoff"] = 5
        clean = validate_recipe(recipe)
        self.assertNotIn("expected", recipe["texts"][0])
        plan = resolved_plan(clean)
        clean["texts"][0]["text"] = "Changed"
        self.assertNotEqual(plan["clips"][0]["text"]["text"], "Changed")
        self.assertEqual(plan["clips"][0]["expected"], "low")
        recipe["voices"][0]["unknown"] = 7
        with self.assertRaisesRegex(SchemaError, "Unknown voice field"):
            validate_recipe(recipe)

    def test_mixed_overlap_is_excluded_from_paid_scoring(self):
        recipe = load_pattern("minimal_pairs")
        recipe["voices"] = [recipe["voices"][0], {"provider": "local", "model": "wav", "voice_id": "x", "language": "en-US"}]
        recipe["transforms"] = [{"type": "overlap", "snr_db": 10}]
        restricted = resolved_plan(recipe)
        allowed = resolved_plan(recipe, score_local=True)
        self.assertEqual(sum(variant["score_enabled"] for variant in restricted["variants"]), 2)
        self.assertTrue(all(variant["score_enabled"] for variant in allowed["variants"]))
        self.assertGreater(allowed["max_paid_calls"], restricted["max_paid_calls"])
        self.assertNotEqual(allowed["plan_hash"], restricted["plan_hash"])

    def test_gemini_requires_declared_audio_and_joins_pcm(self):
        call = tts_call(clip_specs(load_pattern("minimal_pairs"))[0])

        def part(mime, raw):
            return {"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode()}}

        for mime in ("application/octet-stream", "audio/raw", "audio/pcm", "audio/L16;rate=8000"):
            with self.subTest(mime=mime), self.assertRaises(ProviderError):
                synthesize(call, lambda _: ("application/json", envelope(part(mime, b"\x01\x00"))))
        chunks = envelope(part("audio/L16;rate=24000", b"\x01\x00"), part("audio/l16", b"\x02\x00"))
        self.assertEqual(synthesize(call, lambda _: ("application/json", chunks)), pcm_to_wav(b"\x01\x00\x02\x00"))

    def test_transport_retries_truncation_and_rate_limit_within_cap(self):
        call = tts_call(clip_specs(load_pattern("minimal_pairs"))[0])
        request_plan = {"max_paid_calls": 3, "max_retries_per_call": 2}
        failed_read = MagicMock()
        failed_read.__enter__.return_value.read.side_effect = IncompleteRead(b"partial", 10)
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"complete"
        response.__enter__.return_value.headers = {"Content-Type": "audio/wav"}
        rate_limit = HTTPError(call.url, 429, "Rate limit", {"Retry-After": "2"}, io.BytesIO())
        opener = MagicMock()
        opener.open.side_effect = [failed_read, rate_limit, response]
        with patch.dict("os.environ", {"GEMINI_API_KEY": "fixture"}), \
             patch("openprosody.providers.build_opener", return_value=opener), \
             patch("openprosody.workflow.time.sleep") as pause:
            budget = Budget(request_plan, send)
            self.assertEqual(budget.request(call), ("audio/wav", b"complete"))
            pause.assert_called_once_with(2)
            self.assertEqual(opener.open.call_count, 3)
            with self.assertRaisesRegex(ValueError, "cap exhausted"):
                budget.request(call)
            self.assertEqual(opener.open.call_count, 3)

    def test_scorer_rejects_missing_and_wrong_type_before_return(self):
        scorer = load_pattern("minimal_pairs")["scorers"][0]
        call = scoring_call(scorer, topic="sample", audio=b"voice")
        for value in ({}, {"p_high": 0.5}, {"p_high": 0.7, "cues": 4}, {"p_high": True, "cues": "voice"}):
            with self.subTest(value=value), self.assertRaises(ProviderError):
                score(call, lambda _: ("application/json", envelope({"text": json.dumps(value)})))

    def test_int16_rms_and_silence_invariant_intensity(self):
        wave = np.tile(np.array([24_000, -24_000], dtype=np.int16), 500)
        active = Audio(wave, 24_000, ("a",), "a")
        padded = Audio(np.pad(wave, (37, 1234)), 24_000, ("a",), "a")
        self.assertEqual(active.samples.dtype, np.float64)
        self.assertAlmostEqual(rms(active.samples), 24_000 / 32_768)
        for key in ("intensity_range_dbfs", "intensity_mean_db"):
            self.assertEqual(core_acoustics(active)[key], core_acoustics(padded)[key])

    def test_quiet_active_frames_keep_their_range(self):
        tone = np.tile([0.001, -0.001], 4_800)
        samples = np.concatenate([tone, tone * 2])
        def measure(values):
            return core_acoustics(Audio(values, 24_000, ("a",), "a"))

        feature = "intensity_range_dbfs"
        self.assertAlmostEqual(measure(samples)[feature], 20 * np.log10(2))
        self.assertEqual(measure(samples)[feature], measure(np.pad(samples, (732, 988)))[feature])

    def test_fractional_averages_and_float_round_trips(self):
        groups = [(1, 0, 0), (1, 1, 0), (-1, -1, -1), (-0.4, -0.4, -0.4)]
        rows = []
        for voice, contrasts in enumerate(groups):
            for text, contrast in enumerate(contrasts):
                for label, probability in (("high", max(contrast, 0)), ("low", max(-contrast, 0))):
                    rows.append({
                        "target_speaker": str(voice), "speaker_ids": [str(voice)], "expected": label,
                        "text_id": str(text), "condition": "clean", "engine": "fixture", "acoustics": {},
                        "scores": {"direct_audio": {"p_high": probability}},
                    })
        estimate = evaluate({"clips": rows})["paired_scores"]["direct_audio"]["permutation"]
        self.assertEqual(estimate["p_two_sided"], 0.875)
        estimate = paired_inference([0.1 + 0.2, -0.1, -0.2, 0.45])["permutation"]
        self.assertEqual(estimate["p_two_sided"], 0.5)

    def test_decimal_residual_is_tie(self):
        result = paired_inference([0.1 + 0.2 - 0.3, 4.16e-17, 0.0, 0.0])
        self.assertEqual(result["voice_wins"], 0)
        self.assertEqual(result["sign_test"]["p_two_sided"], 1.0)
        self.assertEqual(result["permutation"]["p_two_sided"], 1.0)
