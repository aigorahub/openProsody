import base64
import contextlib
import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from openprosody.analysis.decisions import (
    ARMS, calibrate, decision_call, decisions, export_soft_pmfs, normalize, parse_answers,
)
from openprosody.analysis.evidence import extract, validate_findings
from openprosody.analysis.pipeline import execute_analysis, resolve_analysis
from openprosody.analysis.tokens import heard_word_match, views
from openprosody.analysis.transcript import Window, rebase_segments, windows
from openprosody.audio import pcm_to_wav, read_wav
from openprosody.cache import Cache, canonical_bytes, digest
from openprosody.cli import main
from openprosody.eval import evaluate
from openprosody.plugins import CAPABILITIES, register_callable
from openprosody.providers import ProviderError, send
from openprosody.schema import clip_specs, load_pattern, load_prompt
from openprosody.scorers import score, scoring_call
from openprosody.tts import synthesize, tts_call


QUESTIONS = {
    "hesitation": {"type": "yes_no", "instructions": "Does the voice stop before responding?"},
    "tone": {"type": "choice", "instructions": "How does it sound?", "criteria": {"warm": "Friendly", "flat": "Even"}},
    "liking": {"type": "score", "instructions": "How much does the speaker like it?", "criteria": ["Low", "Middle", "High"]},
}
ANSWERS = {"answers": {
    "hesitation": {"type": "noul", "noul": 0.2},
    "tone": {"type": "choice", "probabilities": {"flat": 0.24, "warm": 0.76}},
    "liking": {"type": "score", "probabilities": {"0": 0.11, "1": 0.30, "2": 0.60}},
}}


class AnalysisTests(unittest.TestCase):
    def test_typed_views_strip_only_the_requested_cues(self):
        raw = "[warmly, softer] (.) I *lo::ve* it ↑ [laughs]."
        result = views(raw)
        self.assertEqual(result["plain"], "I love it.")
        self.assertIn("[softer]", result["heard_marks_only"])
        self.assertNotIn("warmly", result["heard_marks_only"])
        self.assertIn("↑", result["heard_marks_only"])
        self.assertIn("warmly", result["all_marks"])
        self.assertTrue(heard_word_match("I love it.", raw))
        self.assertFalse(heard_word_match("I loved it.", raw))

    def test_hyphen_and_mixed_cues_are_filtered_by_type(self):
        text = "I[laughs]like well-known dishes: derrete-se, Comprava-o, sugar-free, wor-."
        self.assertEqual(views(text)["plain"], "I like well-known dishes: derrete-se, Comprava-o, sugar-free, wor.")
        cues = "Fine [nervously coughs and clears throat, warmly whispering, skeptical and slower]."
        self.assertEqual(views(cues)["heard_marks_only"], "Fine [coughs, clears throat, whispering, slower].")
        self.assertEqual(views(cues)["all_marks"], cues)

    def test_acoustic_modifiers_and_cues_keep_their_wording(self):
        for cue in ("rising pitch", "falling pitch", "short pause", "long pause", "softly",
                    "creaky voice", "speeds up", "trailing off", "drawn out", "cut off", "monotone", "breathy"):
            with self.subTest(cue=cue):
                self.assertEqual(views(f"[{cue} sarcastic]")["heard_marks_only"], f"[{cue}]")

    def test_acoustic_modifiers_do_not_keep_judged_affective_phrases(self):
        for mark in ("high enthusiasm", "low confidence", "rising frustration"):
            self.assertEqual(views(f"[{mark}] Yes.")["heard_marks_only"], "Yes.")
        for mark in ("rising pitch", "high", "short breath", "high rate"):
            self.assertEqual(views(f"[{mark}] Yes.")["heard_marks_only"], f"[{mark}] Yes.")
        self.assertEqual(views("[high enthusiasm, rising pitch]")["heard_marks_only"], "[rising pitch]")

    def test_stored_showcase_transcript_views_match_parser_for_every_clip(self):
        showcase = Path(__file__).resolve().parents[1] / "web/examples/provenance.json"
        rows = json.loads(showcase.read_text())["clips"]
        self.assertEqual(len(rows), 4)
        for row in rows:
            with self.subTest(clip=row["id"]):
                actual = views(row["transcript"]["annotated"])
                for name in ("plain", "heard_marks_only", "all_marks"):
                    self.assertEqual(actual[name], row["transcript"][name])
                self.assertEqual(actual["all_marks"], row["transcript"]["annotated"])

    def test_evidence_requires_offsets_to_disambiguate_repeated_words(self):
        chunks = [{"segment_id": "x", "text": "[warmly] fine [skeptical] fine."}]
        chosen = {"segment_id": "x", "quote": "Fine!", "start_token": 1, "end_token": 2,
                  "insight": "The second reply sounds skeptical."}
        findings = [chosen | {"quote": "fine.", "annotated": "[skeptical] fine."}]
        expected = {"findings": findings, "dropped_findings_count": 3}
        self.assertEqual(validate_findings(chunks, [chosen]), findings)
        broken = [
            {"segment_id": "x", "quote": "fine"},
            chosen | {"start_token": 0, "quote": "great"},
            chosen | {"end_token": 3},
        ]
        response = {"candidates": [{"content": {"parts": [{"text": json.dumps({"findings": [*broken, chosen]})}]}}]}
        with tempfile.TemporaryDirectory() as area:
            cache = Cache(Path(area))
            with self.assertLogs("openprosody.analysis.evidence", level="WARNING") as log:
                self.assertEqual(extract(chunks, cache, lambda _: ("application/json", canonical_bytes(response))), expected)
            self.assertEqual(len(log.records), 3)
            never = MagicMock(side_effect=AssertionError("Offline should replay"))
            source, output = cache.root / "transcript.json", cache.root / "evidence.json"
            source.write_text(json.dumps({"segments": chunks}))
            plan = resolve_analysis("evidence", source, output, offline=True)
            execute_analysis(plan, cache.root, never)
            self.assertEqual(json.loads(output.read_text()), expected | {"paid_calls": 0})
            never.assert_not_called()

    def test_window_offsets_use_actual_anchor_and_preserve_overlap(self):
        self.assertEqual(windows(1500, 1), [Window(0, 600, 0), Window(600, 1200, 300), Window(1200, 1500, 300)])
        rows = rebase_segments([
            {"start": 15.0, "end": 16.7, "speaker": "s", "text": "I agree"},
            {"start": 15.5, "end": 16.0, "speaker": None, "text": "[laughs]"},
        ], Window(6000, 12000, 150), 10)
        self.assertEqual([row["start_sample"] for row in rows], [6000, 6005])
        self.assertIsNone(rows[1]["speaker"])
        with self.assertRaisesRegex(ValueError, "speaker anchor"):
            rebase_segments([{"start": 1, "end": 3, "speaker": "s", "text": "prior"}], Window(6000, 12000, 150), 10)

    def test_small_window_timestamp_overruns_clamp_to_exact_samples(self):
        rows = rebase_segments([
            {"start": 14.85, "end": 15.3, "speaker": "s", "text": "Start"},
            {"start": 16.9, "end": 17.25, "speaker": "s", "text": "End"},
        ], Window(6000, 6020, 150), 10)
        self.assertEqual([(row["start_sample"], row["end_sample"]) for row in rows], [(6000, 6003), (6019, 6020)])

    def test_control_rate_excludes_unlabeled_control_from_metrics(self):
        result = evaluate({"clips": [{"control": True, "transcript": "[sighs] Fine.", "expected": None}]})
        self.assertEqual(result["neutral_baseline"], {"clips": 1, "transcribed": 1, "with_cues": 1})
        self.assertEqual(result["clips_evaluated"], 0)

    def test_decisions_call_identity_and_soft_pmf_export(self):
        audio = pcm_to_wav(b"\x01\x00" * 100)
        call = decision_call(QUESTIONS, "audio_direct", audio=audio)
        body = json.loads(call.body)
        self.assertTrue(call.url.endswith("/v1beta/decisions"))
        self.assertEqual(body["model"], "gemini-decision-2")
        self.assertEqual(body["questions"]["hesitation"]["type"], "noul")
        self.assertNotIn("expected", json.dumps(body))
        self.assertNotEqual(call.key, decision_call(QUESTIONS, "audio_direct", audio=audio + b"x").key)
        self.assertNotEqual(call.key, decision_call({"liking": QUESTIONS["liking"]}, "audio_direct", audio=audio).key)
        with tempfile.TemporaryDirectory() as area:
            cache = Cache(Path(area) / "cache")
            value = decisions(QUESTIONS, "audio_direct", cache, lambda _: ("application/json", canonical_bytes(ANSWERS)), audio=audio)
            self.assertEqual(value["tone"]["levels"], ["warm", "flat"])
            self.assertEqual(value["liking"]["levels"], [1, 2, 3])
            self.assertAlmostEqual(value["liking"]["pre_normalization_sum"], 1.01)
            path = Path(area) / "ratings.json"
            audit = export_soft_pmfs([value["liking"] | {"product": "Sample"}], path)
            self.assertEqual(math.fsum(json.loads(path.read_text())[0]["probs"]), 1)
            self.assertIn("weight = 0", audit.read_text())
            never = MagicMock(side_effect=AssertionError("Offline should replay"))
            self.assertEqual(value, decisions(QUESTIONS, "audio_direct", Cache(cache.root, offline=True), never, audio=audio))
            never.assert_not_called()
        for values in ([0, 0], [1, -0.1], [float("nan"), 1], [1e308, 1e308]):
            with self.assertRaises(ValueError):
                normalize(values)
        value = parse_answers({"answers": {"liking": {"logprobs": {"0": -2.0, "2": -1.0}}}},
                              {"liking": QUESTIONS["liking"]}, open_model=True)
        self.assertEqual(value["liking"]["missing_levels"], [2])
        self.assertAlmostEqual(value["liking"]["pre_normalization_sum"], math.exp(-2) + math.exp(-1))
        with tempfile.TemporaryDirectory() as area:
            root = Path(area)
            cache = Cache(root / "cache")
            bad = {"answers": {"liking": {"type": "score", "probabilities": {"0": 1e308, "1": 1e308, "2": 0}}}}
            with self.assertRaisesRegex(ProviderError, "finite mass"):
                decisions({"liking": QUESTIONS["liking"]}, "audio_direct", cache,
                          lambda _: ("application/json", canonical_bytes(bad)), audio=audio)
            self.assertFalse(cache.root.exists())
            entry = value["liking"] | {"product": "sample"}
            with self.assertRaisesRegex(ValueError, "question_id"):
                export_soft_pmfs([entry, entry | {"question_id": "other"}], root / "mixed.json")
            with self.assertRaisesRegex(ValueError, "uniform scale"):
                export_soft_pmfs([entry, entry | {"pmf": [0.5, 0.5]}], root / "mixed.json")

    def test_calibration_uses_disjoint_voices_and_reports_held_out_loss(self):
        fit = [
            {"speaker_id": "a", "pmf": [0.65, 0.35], "observed_index": 0},
            {"speaker_id": "b", "pmf": [0.3, 0.7], "observed_index": 1},
        ]
        test = [
            {"speaker_id": "c", "pmf": [0.7, 0.3], "observed_index": 0},
            {"speaker_id": "d", "pmf": [0.4, 0.6], "observed_index": 1},
        ]
        result = calibrate(fit, test)
        self.assertEqual(result["held_out_n"], 2)
        for score_name in ("brier", "log_loss"):
            self.assertLess(result["calibrated"][score_name], result["raw"][score_name])
        with self.assertRaisesRegex(ValueError, "disjoint"):
            calibrate(fit, test + [fit[0]])

    def test_resolve_rejects_overlap_or_rubric_scale_mismatch_before_spend(self):
        with tempfile.TemporaryDirectory() as area:
            root = Path(area)
            source, rubric, calibration = (root / name for name in ("clip.wav", "rubric.yaml", "calibration.json"))
            source.write_bytes(pcm_to_wav(b"\x01\x00" * 100))
            rubric.write_text(json.dumps(QUESTIONS | {"other": QUESTIONS["liking"]}))
            output = root / "out.json"
            options = {"rubric": rubric, "soft_pmfs": root / "soft.json", "product": "sample"}
            with self.assertRaisesRegex(ValueError, "--question-id"):
                resolve_analysis("decisions", source, output, **options)
            self.assertEqual(resolve_analysis("decisions", source, output, question_id="other", **options)["question_id"], "other")
            for invalid in ([], None, 42, {"audio_direct": []}):
                calibration.write_text(json.dumps(invalid))
                with self.assertRaisesRegex(ValueError, "[Cc]alibration.*object"):
                    resolve_analysis("decisions", source, output, rubric=rubric, calibration=calibration)
            fit = {"speaker_id": "a", "speaker_ids": ["a", "Z"], "observed_index": 0, "pmf": [0.8, 0.1, 0.1]}
            test = fit | {"speaker_id": "b", "speaker_ids": ["b", "Z"]}
            for item, message in ((test, "disjoint"), (test | {"speaker_ids": ["b"], "pmf": [0.8, 0.2]}, "ordered scale")):
                calibration.write_text(json.dumps({"audio_direct": {"liking": {"fit": [fit], "test": [item]}}}))
                with self.assertRaisesRegex(ValueError, message):
                    resolve_analysis("decisions", source, output, rubric=rubric, calibration=calibration)
            self.assertFalse(output.exists())

    def test_showcase_replays_corrected_elevenlabs_transcript(self):
        root = Path(__file__).resolve().parents[1]
        showcase = root / "web/examples"
        rows = json.loads((showcase / "provenance.json").read_text())["clips"]
        row = next(row for row in rows if row["id"] == "elevenlabs-positive")
        records = json.loads((root / "tests/fixtures/replay.json").read_text())["elevenlabs_positive_decisions"]
        wav = (showcase / row["audio"]).read_bytes()
        raw = row["transcript"]["annotated"]
        rubric = load_prompt("decision_rubric")["questions"]
        self.assertIn("derrete-se", row["transcript"]["plain"].casefold())
        self.assertIn("comprava-o", row["transcript"]["plain"].casefold())
        self.assertEqual(views(raw)["plain"], row["transcript"]["plain"])
        with tempfile.TemporaryDirectory() as area:
            cache = Cache(Path(area))
            for key, data in records.items():
                cache.get(key, lambda: base64.b64decode(data))
            offline = Cache(cache.root, offline=True)
            denied = MagicMock(side_effect=AssertionError("Offline should replay"))
            for arm in ARMS:
                result = decisions(rubric, arm, offline, denied, audio=wav, transcript=raw, mime=row["mime"])
                self.assertEqual(result, row["decision_tags"][arm])
            denied.assert_not_called()

    def test_cli_offline_analysis_replays_exact_provider_response(self):
        with tempfile.TemporaryDirectory() as area:
            root = Path(area)
            wav = pcm_to_wav(b"\x01\x00" * 100)
            source = root / "clip.wav"
            source.write_bytes(wav)
            rubric = root / "tags.yaml"
            rubric.write_text(json.dumps(QUESTIONS))
            call = decision_call(QUESTIONS, "audio_direct", audio=wav)
            cache = Cache(root / "cache")
            value = parse_answers(ANSWERS, QUESTIONS)
            cache.get(call.key, lambda: canonical_bytes(value))
            out = root / "analysis.json"
            args = ["analyze", "decisions", str(source), "--rubric", str(rubric), "--output", str(out),
                    "--offline", "--cache", str(cache.root)]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 0)
            self.assertEqual(json.loads(out.read_text())["arms"]["audio_direct"], value)

    def test_dialogue_turn_tagging_uses_exact_audio_ranges(self):
        with tempfile.TemporaryDirectory() as area:
            root = Path(area)
            samples = b"\x01\x00" * 100 + b"\x02\x00" * 100
            wav = pcm_to_wav(samples)
            source = root / "scene.wav"
            source.write_bytes(wav)
            rubric = root / "questions.yaml"
            rubric.write_text(json.dumps(QUESTIONS))
            manifest = root / "scene.json"
            manifest.write_text(json.dumps({
                "audio_sha256": digest(wav), "sample_rate": 24000,
                "turns": [{"turn_id": "second", "speaker_id": "b", "speaker_ids": ["b", "a"], "start_sample": 100, "end_sample": 200}],
            }))
            cache = Cache(root / "cache")
            call = decision_call(QUESTIONS, "audio_direct", audio=pcm_to_wav(samples[200:]))
            cache.get(call.key, lambda: canonical_bytes(parse_answers(ANSWERS, QUESTIONS)))
            output = root / "tags.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main([
                    "analyze", "decisions", str(source), "--turns", str(manifest),
                    "--rubric", str(rubric), "--output", str(output), "--offline", "--cache", str(cache.root),
                ]), 0)
            row = json.loads(output.read_text())["turns"][0]
            self.assertEqual(row["turn_id"], "second")
            self.assertEqual(row["speaker_ids"], ["b", "a"])
            self.assertEqual(row["arms"]["audio_direct"]["liking"]["levels"], [1, 2, 3])


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.area = tempfile.TemporaryDirectory()
        self.addCleanup(self.area.cleanup)
        self.path = Path(self.area.name) / "profiles.json"
        self.config = {
            "profiles": {"speech": {"revision": "r1", "base_url": "http://127.0.0.1:8880/v1",
                                   "capabilities": sorted(CAPABILITIES), "api_key_env": "FIXTURE_SECRET"}},
            "plugins": {},
        }
        self.write_config()
        patcher = patch.dict("os.environ", {"OPENPROSODY_PROFILES": str(self.path), "FIXTURE_SECRET": "fixture"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_config(self):
        self.path.write_text(json.dumps(self.config))

    def test_open_http_wav_pcm_scoring_and_revision_keys(self):
        spec = clip_specs(load_pattern("minimal_pairs"))[0]
        spec["voice"] = spec["voice"] | {"provider": "openai_compat", "profile_id": "speech"}
        call = tts_call(spec)
        wav = pcm_to_wav(b"\x01\x00" * 100)
        self.assertTrue(call.url.endswith("/v1/audio/speech"))
        self.assertEqual(synthesize(call, lambda _: ("application/octet-stream", wav)), wav)
        spec["voice"]["response_format"] = "pcm"
        self.assertEqual(read_wav(synthesize(tts_call(spec), lambda _: ("audio/pcm", wav[44:])), "x").rate, 24_000)
        self.config["profiles"]["speech"]["revision"] = "r2"
        self.write_config()
        self.assertNotEqual(call.key, tts_call(spec).key)
        scorer = load_pattern("minimal_pairs")["scorers"][0] | {"provider": "openai_compat", "profile_id": "speech"}
        query = scoring_call(scorer, topic="test", audio=wav)
        self.assertTrue(query.url.endswith("/v1/chat/completions"))
        self.assertEqual(json.loads(query.body)["messages"][0]["content"][1]["type"], "input_audio")
        response = {"choices": [{"message": {"content": '{"p_high": 0.7, "cues":"rising"}'}}]}
        self.assertEqual(json.loads(score(query, lambda _: ("application/json", canonical_bytes(response))))["p_high"], 0.7)
        self.config["profiles"]["speech"]["capabilities"] = ["chat_text"]
        self.write_config()
        with self.assertRaisesRegex(ValueError, "chat_audio"):
            scoring_call(scorer, topic="test", audio=wav)

    def test_unknown_profiles_and_redirects_do_not_send_to_other_origins(self):
        spec = clip_specs(load_pattern("minimal_pairs"))[0]
        spec["voice"] = spec["voice"] | {"provider": "openai_compat", "profile_id": "unknown"}
        with patch("openprosody.providers.Request") as request:
            with self.assertRaisesRegex(ValueError, "Unknown"):
                tts_call(spec)
            request.assert_not_called()
        spec["voice"]["profile_id"] = "speech"
        call = tts_call(spec)
        opener = MagicMock()
        opener.open.side_effect = HTTPError(call.url, 307, "Location", {"Location": "https://example.invalid/"}, io.BytesIO())
        with patch("openprosody.providers.build_opener", return_value=opener):
            with self.assertRaises(ProviderError) as error:
                send(call)
            self.assertFalse(error.exception.retryable)
            self.assertEqual(opener.open.call_count, 1)

    def test_registered_callable_and_command_use_operator_identity(self):
        wav = pcm_to_wav(b"\x02\x00" * 20)
        with patch.dict("openprosody.plugins.CALLABLES", clear=True):
            register_callable("local-speech", "r1", ["tts"], lambda request: wav)
            spec = clip_specs(load_pattern("minimal_pairs"))[0]
            spec["voice"] = spec["voice"] | {"provider": "plugin", "plugin_id": "local-speech"}
            self.assertEqual(synthesize(tts_call(spec)), wav)
            self.config["plugins"]["local-command"] = {
                "argv": [sys.executable, "-c", f"import sys; sys.stdout.buffer.write(bytes.fromhex('{wav.hex()}'))"],
                "revision": "r1", "capabilities": ["tts"],
            }
            self.write_config()
            spec["voice"]["plugin_id"] = "local-command"
            self.assertEqual(synthesize(tts_call(spec)), wav)
            self.config["plugins"]["local-command"]["timeout"] = 0.1
            self.write_config()
            timed_call = tts_call(spec)
            with patch("openprosody.plugins.subprocess.run", side_effect=subprocess.TimeoutExpired("fixture", 0.1)) as run:
                with self.assertRaisesRegex(ProviderError, "timed out"):
                    synthesize(timed_call)
                self.assertEqual(run.call_args.kwargs["timeout"], 0.1)
            spec["voice"]["plugin_id"] = "unregistered-command"
            with self.assertRaisesRegex(ValueError, "Unknown"):
                tts_call(spec)
