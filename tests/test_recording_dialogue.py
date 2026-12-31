import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import yaml

from openprosody.audio import Audio, encode_wav, read_wav, rms
from openprosody.audio.recording import RATE, STAGES, Stem, render, render_key, resolve_recording
from openprosody.cache import Cache
from openprosody.cli import main
from openprosody.dialogue import execute_dialogue, resolve_dialogue, turn_spec
from openprosody.schema import SchemaError, load_pattern
from openprosody.tts import tts_call


def speaker(name, gain=0.25, n=12_000, freq=600):
    samples = gain * np.sin(2 * np.pi * freq * np.arange(n) / RATE)
    return Stem(Audio(samples, RATE, (name,), name))


class DSPTests(unittest.TestCase):
    def test_noise_reference_stays_fixed_for_a_quieter_longer_take(self):
        reference = speaker("one")
        master = resolve_recording({"preset": "studio", "dsp": {"ambient_snr_db": 18}})
        _, loud = render([reference], master, 4, reference=[reference])
        _, quiet = render([speaker("one", 0.125, 16_000)], master, 4, reference=[reference])
        self.assertAlmostEqual(loud["speech_band_snr_db"], 18)
        self.assertLess(quiet["speech_band_snr_db"], 13)
        self.assertEqual(loud["stages"], STAGES)

    def test_hvac_and_impulses_use_distinct_reference_units(self):
        from openprosody.audio.recording import _active_mask, _room_noise

        stem = speaker("one", freq=1000)
        ref = stem.audio.samples[:-19]
        hvac = resolve_recording({"preset": "studio", "dsp": {"hvac_db": -20}})
        sound = _room_noise(len(ref), ref, hvac, 12, [], [])
        mask = _active_mask(ref)
        self.assertAlmostEqual(20 * np.log10(rms(sound[mask]) / rms(ref[mask])), -20)
        np.testing.assert_array_equal(_room_noise(len(ref) * 2, ref, hvac, 12, [], [])[:len(ref)], sound)
        pulse = Stem(speaker("cup", n=200).audio, start=300)
        clicks = resolve_recording({"preset": "studio", "dsp": {"impulse_db": -6}})
        sound = _room_noise(len(ref), ref, clicks, 12, [], [pulse])
        self.assertAlmostEqual(20 * np.log10(np.max(abs(sound)) / rms(ref[mask])), -6)
        np.testing.assert_array_equal(_room_noise(len(ref) * 2, ref, clicks, 12, [], [pulse])[:len(ref)], sound)

    def test_all_stems_are_keyed_and_study_voice_cannot_be_babble(self):
        voice = speaker("main")
        ref = speaker("main", 0.2)
        babble = speaker("external")
        impulse = speaker("cup")
        preset = resolve_recording("focus_group_table")
        first = render_key([voice], preset, 2, reference=[ref], babble=[babble], impulses=[impulse])
        changes = [
            render_key([voice, speaker("other")], preset, 2, reference=[ref], babble=[babble], impulses=[impulse]),
            render_key([voice], preset, 2, reference=[voice], babble=[babble], impulses=[impulse]),
            render_key([voice], preset, 2, reference=[ref], babble=[speaker("external", 0.4)], impulses=[impulse]),
            render_key([voice], preset, 2, reference=[ref], babble=[babble], impulses=[speaker("cup", n=8)]),
        ]
        self.assertTrue(all(key != first for key in changes))
        with self.assertRaisesRegex(ValueError, "outside the study"):
            render([voice], preset, 2, babble=[voice])

    def test_focus_group_uses_seeded_babble_at_the_configured_speech_band_snr(self):
        from openprosody.audio.recording import _active_mask, _band, _room_noise

        settings = resolve_recording("focus_group_table") | {
            "ambient_snr_db": None, "hvac_db": None, "impulse_db": None,
        }
        ref = speaker("study", n=12_067).audio.samples
        mask = _active_mask(ref)
        first = _room_noise(len(ref), ref, settings, 19, [], [])
        longer = _room_noise(len(ref) * 2, ref, settings, 19, [], [])[:len(ref)]
        self.assertAlmostEqual(20 * np.log10(rms(_band(ref)[mask]) / rms(_band(first)[mask])), 25)
        np.testing.assert_array_equal(first, longer)
        self.assertFalse(np.array_equal(first, _room_noise(len(ref), ref, settings, 20, [], [])))

    def test_agc_clipping_and_dropouts_keep_duration(self):
        source = speaker("s", 0.06, RATE * 2)
        source.audio.samples[RATE:] *= 8
        steady = resolve_recording("studio")
        adaptive = resolve_recording({"preset": "studio", "dsp": {"agc": True}})
        dry, _ = render([source], steady, 4)
        adjusted, _ = render([source], adaptive, 4)
        contrast = lambda values: rms(values[-RATE // 2:]) / rms(values[RATE // 2:RATE])
        self.assertLess(contrast(adjusted.samples), contrast(dry.samples) / 2)
        clip = resolve_recording({"preset": "studio", "dsp": {"preamp_db": 30}})
        clipped, info = render([source], clip, 4)
        self.assertEqual(float(np.max(abs(clipped.samples))), 1)
        self.assertGreater(info["clipped_fraction"], 0)
        soft = resolve_recording({"preset": "studio", "dsp": {"preamp_db": 12, "clip": "soft"}})
        _, soft_info = render([source], soft, 4)
        self.assertGreater(soft_info["pre_clip_over_full_scale_fraction"], 0)
        self.assertEqual(soft_info["clipped_fraction"], 0)
        decoded = read_wav(encode_wav(clipped), "s").samples
        self.assertEqual(info["final_dbfs"], 20 * np.log10(rms(decoded)))
        self.assertEqual(info["clipped_fraction"], np.mean((decoded == -1) | (decoded == 32767 / 32768)))
        packet = resolve_recording({"preset": "phone_call", "dsp": {"dropout_probability": 1.0, "dropout_continue": 1.0}})
        lost, info = render([source], packet, 4)
        normal, _ = render([source], packet | {"dropout_probability": 0}, 4)
        self.assertEqual(len(lost.samples), len(normal.samples))
        self.assertGreater(info["missing_packets"], 0)

    def test_room_noise_passes_through_capsule_eq(self):
        from openprosody.audio.recording import _band

        source = speaker("main")
        config = resolve_recording({"preset": "studio", "dsp": {
            "mic_hz": [300, 1000], "hvac_db": -20, "ambient_snr_db": 25,
        }})
        actual, _ = render([source], config, 10)
        wide, _ = render([source], config | {"mic_hz": [20, 11000]}, 10)
        self.assertLess(rms(_band(actual.samples, (1500, 8000))), rms(_band(wide.samples, (1500, 8000))))


class SceneTests(unittest.TestCase):
    def test_short_backchannel_keeps_next_turn_after_long_talk_and_checks_babble(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = load_pattern("interview_simulation")
            recipe["turns"] = recipe["turns"][:3]
            first, short, third = recipe["turns"]
            first["pause_ms"] = third["pause_ms"] = 0
            third["speaker_id"] = first["speaker_id"]
            third.pop("overlap_ms", None)
            short["overlap_ms"] = 200
            short.pop("pause_ms", None)
            recipe["local_audio"] = "wavs"
            (root / "wavs").mkdir()
            for participant in recipe["participants"]:
                participant.update(provider="local", model="wav", distance_m=1.0)
            for i, (turn, length) in enumerate(zip(recipe["turns"], [12_000, 1_200, 2_400], strict=True)):
                wav = encode_wav(speaker(turn["speaker_id"], n=length, freq=440 + i * 40).audio)
                (root / "wavs" / (turn["turn_id"] + ".wav")).write_bytes(wav)

            def resolve():
                return resolve_dialogue(root / "scene.yaml", recipe, output=root / "out", offline=True,
                                        score_local=False, recipe_sha256="fixture")

            recipe["babble"] = [{"path": "missing.wav", "speaker_id": "outside"}]
            with self.assertRaisesRegex(SchemaError, "missing"):
                resolve()
            recipe["babble"][0]["speaker_id"] = first["speaker_id"]
            with self.assertRaisesRegex(SchemaError, "outside the study"):
                resolve()
            recipe["babble"][0] = {"path": "missing.wav", "speaker_id": "outside",
                                    "voice_id": recipe["participants"][0]["voice_id"]}
            with self.assertRaisesRegex(SchemaError, "outside the study"):
                resolve()
            recipe["babble"][0] = {"path": f"wavs/{first['turn_id']}.wav", "speaker_id": "outside"}
            with self.assertRaisesRegex(SchemaError, "outside the study"):
                resolve()
            external = root / "outside.wav"
            external.write_bytes(encode_wav(speaker("outside", n=4_000).audio))
            recipe["recording"] = "focus_group_table"
            recipe["babble"] = [{"path": external.name, "speaker_id": "outside"}]
            scene = execute_dialogue(resolve(), root / "cache", lambda _: self.fail("Unexpected provider call"))
            first, short, third = scene["turns"]
            self.assertLess(short["end_sample"], first["end_sample"])
            self.assertEqual(third["start_sample"], first["end_sample"])
            self.assertEqual(scene["recording"]["preset"], "focus_group_table")

    def test_interview_rejects_cached_later_turn_matching_babble_before_any_call(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = load_pattern("interview_simulation")
            recipe["babble"] = [{"path": "outside.wav", "speaker_id": "outside"}]
            audio = encode_wav(speaker("outside").audio)
            (root / "outside.wav").write_bytes(audio)
            plan = resolve_dialogue(root / "scene.yaml", recipe, output=root / "out", offline=False,
                                    score_local=False, recipe_sha256="fixture")
            participants = {row["speaker_id"]: row for row in recipe["participants"]}
            first, second = recipe["turns"][:2]
            seed = recipe.get("seed", 0)
            cache = Cache(root / "cache")
            first_call = tts_call(turn_spec(first, participants[first["speaker_id"]]), seed=seed)
            second_call = tts_call(turn_spec(second, participants[second["speaker_id"]]), seed=seed + 1)
            cache.get(second_call.key, lambda: audio)
            self.assertIsNone(cache.read(first_call.key))
            provider = Mock(side_effect=AssertionError("Pre-call check must prevent transport"))
            with self.assertRaisesRegex(SchemaError, "outside the study"):
                execute_dialogue(plan, cache.root, provider)
            provider.assert_not_called()

    def test_registered_scenes_replay_with_matching_exports(self):
        names = ("interview_simulation", "focus_group_simulation", "social_conversation")
        with tempfile.TemporaryDirectory() as area:
            root = Path(area)
            for name in names:
                with self.subTest(name=name):
                    recipe = load_pattern(name)
                    source = root / f"{name}.yaml"
                    source.write_text(yaml.safe_dump(recipe))
                    participants = {row["speaker_id"]: row for row in recipe["participants"]}
                    cache = root / "cache"
                    out = root / name
                    options = [str(source), "--output", str(out), "--offline"]
                    with contextlib.redirect_stdout(io.StringIO()) as preview:
                        self.assertEqual(main(["dry-run", *options]), 0)
                    plan = json.loads(preview.getvalue())
                    self.assertEqual(plan["max_paid_calls"], 0)
                    self.assertEqual(len(plan["planned_calls"]), len(recipe["turns"]))
                    for i, turn in enumerate(recipe["turns"]):
                        who = participants[turn["speaker_id"]]
                        call = tts_call(turn_spec(turn, who), seed=recipe["seed"] + i)
                        path = cache / call.key[:2] / call.key[2:]
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(encode_wav(speaker(turn["speaker_id"], n=10_000, freq=440 + i * 40).audio))
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(main(["dialogue", *options, "--cache", str(cache),
                                               "--plan-hash", plan["plan_hash"]]), 0)
                    manifest = json.loads((out / "dialogue_manifest.json").read_text())
                    wave = read_wav((out / "dialogue.wav").read_bytes(), "scene")
                    self.assertEqual(wave.rate, RATE)
                    table = list(csv.DictReader(io.StringIO((out / "turns.csv").read_text())))
                    rttm = [line.split() for line in (out / "diarization.rttm").read_text().splitlines()]
                    self.assertEqual(manifest["paid_calls"], 0)
                    self.assertEqual(len(table), len(rttm))
                    self.assertTrue(any(len(row["speaker_ids"]) > 1 for row in manifest["turns"]))
                    for row, tab, turn in zip(manifest["turns"], table, rttm, strict=True):
                        self.assertEqual(row["start_sample"], int(tab["start_sample"]))
                        self.assertEqual(row["start_sample"], round(float(turn[3]) * RATE))
                        self.assertEqual(row["end_sample"] - row["start_sample"], round(float(turn[4]) * RATE))
                        self.assertEqual(row["speaker_id"], turn[7])
                    self.assertGreaterEqual(len(wave.samples), max(row["end_sample"] for row in manifest["turns"]))
