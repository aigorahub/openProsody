import base64
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from openprosody.audio import encode_wav, noise, overlap, pcm_to_wav, read_wav, rms
from openprosody.extractors import core_acoustics, proxy_lexicon
from openprosody.extractors.wav2vec2 import FILES, REVISION, verify_snapshot
from openprosody.providers import ProviderError
from openprosody.schema import clip_specs, load_pattern, load_prompt
from openprosody.scorers import score, scoring_call, strip_marks
from openprosody.tts import local_audio, synthesize, tts_call


def envelope(part):
    return json.dumps({"candidates": [{"content": {"parts": [part]}}]}).encode()


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.raw = (np.sin(np.arange(2400) * 0.04) * 12000).astype("<i2").tobytes()
        self.wav = pcm_to_wav(self.raw)

    def test_gemini_wav_and_pcm(self):
        clip = clip_specs(load_pattern("minimal_pairs"))[0]
        call = tts_call(clip)
        self.assertTrue(call.url.endswith("/models/gemini-3.8-flash-tts:generateContent"))
        part = json.loads(call.body)["contents"][0]["parts"][0]
        self.assertEqual(part["text"], clip["text"]["text"])
        self.assertIn("en-US", part["speechMetadata"]["style"])
        for mime, payload in [("audio/wav", self.wav), ("audio/L16;rate=24000", self.raw)]:
            response = envelope({"inlineData": {"mimeType": mime, "data": base64.b64encode(payload).decode()}})
            self.assertEqual(synthesize(call, lambda request: ("application/json", response)), self.wav)
        self.assertEqual(len(self.wav) - len(self.raw), 44)

    def test_eleven_pcm_into_deterministic_noise_and_overlap(self):
        clip = next(c for c in clip_specs(load_pattern("minimal_pairs")) if c["voice"]["provider"] == "elevenlabs")
        call = tts_call(clip, seed=42)
        self.assertIn("output_format=pcm_24000", call.url)
        self.assertEqual(json.loads(call.body)["model_id"], "eleven_v4")
        wav = synthesize(call, lambda request: ("audio/pcm", self.raw))
        target = read_wav(wav, "speaker-1")
        second = read_wav(self.wav, "speaker-2")
        self.assertEqual(target.rate, 24000)
        mixed = overlap(target, second, 6)
        self.assertEqual(mixed.target_speaker, "speaker-1")
        self.assertEqual(mixed.speaker_ids, ("speaker-1", "speaker-2"))
        self.assertAlmostEqual(rms(mixed.samples - target.samples) / rms(second.samples), 10 ** (-6 / 20))
        self.assertEqual(encode_wav(noise(mixed, 12, 2)), encode_wav(noise(mixed, 12, 2)))

    def test_local_float_wav_and_path_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            float_file = io.BytesIO()
            wavfile.write(float_file, 16_000, np.array([0.1, -0.2], dtype="float32"))
            data = float_file.getvalue()
            (folder / "one.wav").write_bytes(data)
            self.assertEqual(local_audio(folder, "one", "speaker"), data)
            self.assertEqual(read_wav(data, "speaker").rate, 16000)
            self.assertEqual(core_acoustics(read_wav(data, "speaker"))["duration_s"], 2 / 16000)
            with self.assertRaisesRegex(ValueError, "clip ID"):
                local_audio(folder, "../one", "speaker")

    def test_response_schema_and_cache_include_selected_rubric(self):
        scorer = {
            "type": "direct_audio", "model": "gemini-4-carbon", "prompt": "builtin:direct_audio",
            "definition": load_prompt("direct_audio"),
        }
        request = scoring_call(scorer, topic="beverage", audio=self.wav)
        prompt = scorer["definition"] | {"criteria": {"high": "A new rule."}}
        changed = scoring_call(scorer | {"definition": prompt}, topic="beverage", audio=self.wav)
        self.assertNotEqual(request.key, changed.key)
        response = envelope({"text": '{"p_high":0.8,"cues":"falling intonation"}'})
        self.assertEqual(json.loads(score(request, lambda call: ("application/json", response)))["p_high"], 0.8)
        invalid = envelope({"text": '{"p_high":1.8}'})
        with self.assertRaises(ProviderError):
            score(request, lambda call: ("application/json", invalid))
        self.assertEqual(strip_marks("It [pause] was [laughs] fine."), "It was fine.")

    def test_optional_extras_stay_lazy_and_bad_snapshot_is_rejected(self):
        self.assertFalse({"parselmouth", "opensmile", "torch", "transformers"} & set(sys.modules))
        self.assertEqual(proxy_lexicon("I did not like it.")["negation_flips"], 1)
        self.assertEqual(len(REVISION), 40)
        self.assertTrue(all(len(value) == 64 for value in FILES.values()))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "config.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "Checkpoint SHA256 mismatch"):
                verify_snapshot(path)
