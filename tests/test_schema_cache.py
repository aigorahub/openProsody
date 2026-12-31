import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openprosody.cache import Cache, OfflineMiss, request_key
from openprosody.cli import main
from openprosody.schema import (
    PATTERNS, PROMPTS, SchemaError, clip_specs, load_comments, load_pattern, load_prompt,
    resolved_plan, validate_recipe,
)


class RecipeTests(unittest.TestCase):
    def test_resources_and_language_pairing(self):
        for name in PATTERNS:
            recipe = load_pattern(name)
            if recipe.get("kind") != "dialogue":
                self.assertGreaterEqual(len({v["voice_id"] for v in recipe["voices"] if v["provider"] == "gemini"}), 8)
        for name in PROMPTS:
            self.assertIn("response_schema", load_prompt(name))
        clips = clip_specs(load_pattern("cross_dialect"))
        self.assertEqual(len(clips), 64)
        self.assertTrue(all(c["text"]["language"] == c["voice"]["language"] for c in clips))
        self.assertEqual(len({c["id"] for c in clips}), len(clips))

    def test_optional_voice_languages_and_comment_control_flags(self):
        recipe = load_pattern("minimal_pairs")
        recipe["voices"][0].pop("language")
        recipe["texts"][0].pop("language")
        validate_recipe(recipe)
        self.assertTrue(any("language" not in clip["voice"] for clip in clip_specs(recipe)))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, data in (
                ("input.csv", "id,topic,text,control\n1,topic,one,true\n2,topic,two,\n"),
                ("input.json", '[{"id":"1","topic":"topic","text":"one","control":true},{"id":"2","topic":"topic","text":"two"}]'),
            ):
                path = root / name
                path.write_text(data)
                rows, _ = load_comments(path, root / "out")
                self.assertIs(rows[0]["control"], True)
                self.assertNotIn("control", rows[1])

    def test_label_precedence_and_plan_change(self):
        recipe = load_pattern("minimal_pairs")
        recipe["texts"][0]["liking_score"] = 5
        recipe["liking_score_cutoff"] = 6
        recipe["label_overrides"] = [{"text_id": "sample", "delivery_id": "warm", "expected": "high"}]
        validate_recipe(recipe)
        before = resolved_plan(recipe)
        self.assertEqual([clip["expected"] for clip in before["clips"][:2]], ["high", "low"])
        changed = copy.deepcopy(recipe)
        changed["deliveries"][0]["direction"] = "Speak very slowly."
        self.assertNotEqual(before["plan_hash"], resolved_plan(changed)["plan_hash"])
        self.assertEqual(resolved_plan(changed, offline=True)["max_paid_calls"], 0)

    def test_input_aliases_fail_before_read(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "input.csv"
            path.touch()
            hard_link, symbolic_link = Path(root) / "hard", Path(root) / "symbolic"
            os.link(path, hard_link)
            symbolic_link.symlink_to(path)
            with patch.object(Path, "read_bytes", side_effect=AssertionError("Unexpected read")):
                for alias in (path, hard_link, symbolic_link):
                    with self.assertRaisesRegex(SchemaError, "different files"):
                        load_comments(path, alias)

    def test_private_and_unknown_headers_fail_before_writes(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            output = root / "output"
            for name, data, error in [
                ("input.csv", "id,topic,text,ParticipantName\n1,topic,words,value\n", "PII"),
                ("input.json", '[{"id":"1","topic":"topic","text":"words","invalid":3}]', "unknown"),
            ]:
                path = root / name
                path.write_text(data)
                with self.assertRaisesRegex(SchemaError, error):
                    load_comments(path, output)
                self.assertFalse(output.exists())

    def test_cli_refuses_to_replace_an_existing_file(self):
        with tempfile.TemporaryDirectory() as root:
            recipe = Path(root) / "recipe.yaml"
            self.assertEqual(main(["init", "minimal_pairs", str(recipe)]), 0)
            self.assertEqual(main(["init", "minimal_pairs", str(recipe)]), 2)


class CacheTests(unittest.TestCase):
    def test_request_change_misses_without_network_or_writes(self):
        request = dict(stage="score", model_id="one", voice="one", direction="warm",
                       prompt="one", criteria={"high": "one"}, transforms=[{"snr": 2}])
        with tempfile.TemporaryDirectory() as root:
            key = request_key(**request)
            self.assertEqual(Cache(Path(root)).get(key, lambda: b"value"), b"value")
            offline = Cache(Path(root), offline=True)

            def forbidden():
                self.fail("Offline miss must not run a provider")

            self.assertEqual(offline.get(key, forbidden), b"value")
            for field in ("model_id", "voice", "direction", "prompt", "criteria", "transforms"):
                with self.subTest(field=field), self.assertRaises(OfflineMiss):
                    offline.get(request_key(**(request | {field: "different"})), forbidden)
            self.assertEqual(len(list(Path(root).glob("*/*"))), 1)
