import base64
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

from openprosody.audio import pcm_to_wav
from openprosody.cache import Cache
from openprosody.cli import main
from openprosody.providers import ProviderError
from openprosody.schema import SchemaError, load_pattern
from openprosody.tts import tts_call
from openprosody.workflow import resolve_run, run_confirmed


def recipe_file(root: Path) -> Path:
    path = root / "study.yaml"
    if main(["init", "minimal_pairs", str(path)]):
        raise AssertionError("Could not initialize recipe")
    recipe = yaml.safe_load(path.read_text())
    recipe["voices"] = recipe["voices"][:1]
    recipe["scorers"] = []
    recipe["max_retries"] = 1
    path.write_text(yaml.safe_dump(recipe))
    return path


def mutate_recipe(path: Path) -> None:
    recipe = yaml.safe_load(path.read_text())
    recipe["deliveries"][0]["direction"] = "Use a very long pause."
    path.write_text(yaml.safe_dump(recipe))


def no_network(*args):
    raise AssertionError("Confirmation refusal must prevent outbound requests")


class WorkflowTests(unittest.TestCase):
    def test_cli_refuses_plan_drift_and_retry_overrun(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = recipe_file(root)

            def arguments():
                plan = resolve_run(recipe)
                return ["run", str(recipe), "--yes", "--plan-hash", plan["plan_hash"], "--cache", str(root / "cache")]

            first = arguments()
            mutate_recipe(recipe)
            with patch("openprosody.workflow.send", side_effect=no_network) as provider:
                with contextlib.redirect_stderr(io.StringIO()) as error:
                    self.assertEqual(main(first), 2)
                self.assertIn("Plan changed", error.getvalue())
                provider.assert_not_called()
            with patch("openprosody.workflow.send", side_effect=ProviderError("rate limited", retryable=True)) as provider:
                with contextlib.redirect_stderr(io.StringIO()) as error:
                    self.assertEqual(main(arguments()), 2)
                self.assertIn("Confirmed retry cap exhausted", error.getvalue())
                self.assertEqual(provider.call_count, 2)
            self.assertFalse((root / "runs").exists())

    def test_local_wav_run_defaults_to_no_provider_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = recipe_file(root)
            recipe = yaml.safe_load(path.read_text())
            recipe.pop("default_tts_provider")
            recipe["voices"] = [{"provider": "local", "model": "wav", "voice_id": "voice 1", "language": "en-US"}]
            recipe["deliveries"] = recipe["deliveries"][:1]
            recipe["local_audio"] = "wavs"
            recipe["scorers"] = [{
                "type": "direct_audio", "provider": "gemini", "model": "gemini-4-carbon", "prompt": "builtin:direct_audio",
            }]
            path.write_text(yaml.safe_dump(recipe))
            (root / "wavs").mkdir()
            (root / "wavs/sample~voice%201~warm.wav").write_bytes(pcm_to_wav(b"\x01\x00" * 1024))
            with patch("openprosody.workflow.send", side_effect=no_network) as provider:
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["run", str(path), "--offline", "--cache", str(root / "cache")]), 0)
                provider.assert_not_called()
                self.assertTrue((root / "runs/minimal_pairs/manifest.json").is_file())

    def test_empty_recording_options_resolve_and_skipped_overlap_inherits_only_word_check(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = recipe_file(root)
            recipe = yaml.safe_load(path.read_text())
            recipe["voices"].append({"provider": "local", "model": "wav", "voice_id": "Local", "language": "en-US"})
            recipe["local_audio"] = "wavs"
            recipe["deliveries"] = recipe["deliveries"][:1]
            recipe["scorers"] = [scorer for scorer in load_pattern("minimal_pairs")["scorers"]
                                 if scorer["type"] == "annotated_verbatim"]
            for scorer in recipe["scorers"]:
                scorer.pop("definition", None)
            recipe["recording"] = {}
            recipe["transforms"] = [{"type": "overlap", "snr_db": 10}]
            path.write_text(yaml.safe_dump(recipe))
            wav = pcm_to_wav(b"\x01\x00\xff\xff" * 600)
            (root / "wavs").mkdir()
            (root / "wavs/sample~Local~warm.wav").write_bytes(wav)

            def transport(call):
                body = json.loads(call.body)
                if body["generationConfig"].get("responseModalities") == ["AUDIO"]:
                    part = {"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav).decode()}}
                else:
                    part = {"text": json.dumps({"transcript": recipe["texts"][0]["text"]})}
                return "application/json", json.dumps({"candidates": [{"content": {"parts": [part]}}]}).encode()

            def resolve():
                return resolve_run(path, provider="all")

            plan = resolve()
            result = run_confirmed(resolve, plan["plan_hash"], root / "cache", transport=transport)
            overlap = next(row for row in result["clips"] if row["engine"] == "gemini" and row["condition"].startswith("overlap"))
            self.assertIs(overlap["heard_word_match"], True)
            self.assertIsNone(overlap["transcript"])
            self.assertIsNone(overlap["degraded_transcript_word_match"])
            studio = next(row for row in result["clips"] if row["condition"] == "studio/medium")
            self.assertEqual(studio["recording"]["preset"], "studio")
            self.assertEqual(studio["recording"]["intensity"], "medium")

    def test_report_preserves_ungrouped_diagnostic_for_the_same_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"study": "Study", "question": "Question", "clips": []}))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["eval", str(manifest), "--ungrouped"]), 0)
                result = (root / "evaluation.json").read_bytes()
                self.assertIn(b"ungrouped_diagnostic", result)
                self.assertEqual(main(["report", str(manifest)]), 0)
                self.assertEqual((root / "evaluation.json").read_bytes(), result)
                manifest.write_text(json.dumps({"study": "Different manifest", "question": "Question", "clips": []}))
                self.assertEqual(main(["report", str(manifest)]), 0)
                self.assertNotIn(b"ungrouped_diagnostic", (root / "evaluation.json").read_bytes())

    def test_cached_later_clip_or_retake_cannot_supply_babble(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = recipe_file(root)
            recipe = yaml.safe_load(path.read_text())
            recipe["babble"] = [{"path": "outside.wav", "speaker_id": "outside"}]
            recipe["max_retakes"] = 1
            recipe["scorers"] = [{
                "type": "annotated_verbatim", "provider": "gemini", "model": "gemini-4-carbon",
                "prompt": "builtin:prosody_transcript",
            }]
            path.write_text(yaml.safe_dump(recipe))
            wav = pcm_to_wav(b"\x01\x00\xff\xff" * 600)
            (root / "outside.wav").write_bytes(wav)

            def resolve():
                return resolve_run(path)

            plan = resolve()
            seed = recipe.get("seed", 0)
            first, second = plan["clips"]
            for attempt in (0, 1):
                with self.subTest(attempt=attempt):
                    cache = Cache(root / f"cache-{attempt}")
                    cache.get(tts_call(second, seed=seed + attempt).key, lambda: wav)
                    self.assertIsNone(cache.read(tts_call(first, seed=seed).key))
                    provider = Mock(side_effect=no_network)
                    with self.assertRaisesRegex(SchemaError, "outside the study"):
                        run_confirmed(resolve, plan["plan_hash"], cache.root, transport=provider)
                    provider.assert_not_called()

    def test_dry_run_reports_missing_voice_language_for_tagged_text(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = recipe_file(root)
            recipe = yaml.safe_load(path.read_text())
            voice = recipe["voices"][0]
            recipe["voices"].append({key: value for key, value in voice.items() if key != "language"}
                                    | {"voice_id": "Kore"})
            path.write_text(yaml.safe_dump(recipe))
            with contextlib.redirect_stdout(io.StringIO()) as preview:
                self.assertEqual(main(["dry-run", str(path)]), 0)
            plan = json.loads(preview.getvalue())
            self.assertTrue(any("without a language are skipped" in notice for notice in plan["notices"]))
            self.assertEqual(plan["clips"], len(recipe["deliveries"]))

    def test_cli_offline_cache_miss_does_not_create_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = recipe_file(root)
            with patch("openprosody.workflow.send", side_effect=no_network) as provider:
                with contextlib.redirect_stderr(io.StringIO()) as error:
                    command = ["run", str(recipe), "--offline", "--cache", str(root / "cache")]
                    self.assertEqual(main(command), 2)
                self.assertIn("Offline cache miss", error.getvalue())
                provider.assert_not_called()
                self.assertFalse((root / "runs").exists())
                self.assertFalse((root / "cache").exists())


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "Dashboard extra is tested in its own job")
class DashboardTests(unittest.TestCase):
    def app(self, source: Path, cache: Path):
        from streamlit.testing.v1 import AppTest
        from openprosody.dashboard import __file__ as package_file

        app = AppTest.from_file(str(Path(package_file).with_name("app.py"))).run()
        app.text_input[0].set_value(str(source))
        app.text_input[1].set_value(str(cache))
        app.checkbox[0].uncheck()
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.button[1].label, "Run")
        return app

    def test_run_button_refuses_drift_and_retry_overrun(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = recipe_file(root)
            app = self.app(source, root / "cache")
            mutate_recipe(source)
            with patch("openprosody.workflow.send", side_effect=no_network) as provider:
                app.button[1].click().run()
                self.assertIn("Plan changed", app.error[0].value)
                provider.assert_not_called()
            app.button[0].click().run()
            with patch("openprosody.workflow.send", side_effect=ProviderError("rate limited", retryable=True)) as provider:
                app.button[1].click().run()
                self.assertIn("Confirmed retry cap exhausted", app.error[0].value)
                self.assertEqual(provider.call_count, 2)
            self.assertFalse(app.exception)
            self.assertFalse((root / "runs").exists())
