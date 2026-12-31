import unittest

from openprosody.eval import acoustic_cv, evaluate, heard_word_match, paired_inference, speaker_folds, transfer


def rows_for(voices, *, language="en-US"):
    return [
        {
            "id": f"{language}-{voice}-{label}", "target_speaker": voice, "speaker_ids": [voice],
            "acoustics": {"duration_s": 1 + index / 10, "pitch_sd_hz": 11 + index + 20 * (label == "high")},
            "expected": label, "text_id": "item", "engine": "gemini", "condition": "clean",
            "language": language, "heard_word_match": True,
            "scores": {"direct_audio": {"p_high": 0.9 if label == "high" else 0.2}},
        }
        for index, voice in enumerate(voices)
        for label in ("high", "low")
    ]


class EvaluationTests(unittest.TestCase):
    def test_overlap_purges_all_constituent_speakers_from_training(self):
        rows = rows_for(["a", "b", "c", "d"])
        rows[0]["speaker_ids"] = ["a", "b"]
        train, test = next(speaker_folds(rows))
        self.assertEqual(test, [0, 1])
        self.assertTrue(train)
        self.assertFalse(any(set(rows[index]["speaker_ids"]) & {"a", "b"} for index in train))

    def test_loso_vs_ungrouped_and_missing_labels(self):
        rows = rows_for(["a", "b", "c", "d"])
        markers = ("duration_s", "rms_dbfs", "pitch_min_hz", "pitch_max_hz")
        for index, row in enumerate(rows):
            # Only speaker identity identifies the label. It cannot generalize to a new speaker.
            row["expected"] = "high" if index < 4 else "low"
            row["acoustics"] = {feature: int(marker == index // 2) for marker, feature in enumerate(markers)}
        grouped, _ = acoustic_cv(rows)
        ungrouped, _ = acoustic_cv(rows, ungrouped=True, seed=5)
        self.assertEqual(grouped["n"], len(rows))
        self.assertEqual(ungrouped["n"], len(rows))
        self.assertLess(grouped["auc"], ungrouped["auc"])
        rows[0]["expected"] = None
        with self.assertRaisesRegex(ValueError, "requires expected"):
            evaluate({"clips": rows})

    def test_transfer_selection_never_uses_target_labels(self):
        source = rows_for(["a", "b", "c", "d"], language="pt-PT")
        target = rows_for(["a", "e", "f"], language="pt-BR")
        one = transfer(source, target)
        for row in target:
            row["expected"] = "low" if row["expected"] == "high" else "high"
        other = transfer(source, target)
        self.assertEqual(one["source_loso_auc"], other["source_loso_auc"])
        self.assertEqual(one["model"], other["model"])
        self.assertEqual(one["shared_speakers"], ["a"])
        self.assertEqual(one["held_out_voice_target"]["n"], 4)
        self.assertEqual(one["held_out_voice_target"]["auc"], 1 - other["held_out_voice_target"]["auc"])

    def test_exact_swaps_monte_carlo_and_sign_test(self):
        exact = paired_inference([1, 1, 1, 1])
        self.assertEqual(exact["permutation"]["draws"], 16)
        self.assertEqual(exact["permutation"]["p_two_sided"], 0.125)
        self.assertEqual(exact["sign_test"]["p_two_sided"], 0.125)
        tied = paired_inference([1, 1, 1, 0])
        self.assertEqual(tied["permutation"]["p_two_sided"], 0.25)
        self.assertEqual(tied["voice_ties"], 1)
        edge = paired_inference([1] * 20)
        self.assertEqual(edge["permutation"]["draws"], 2**20)
        self.assertEqual(edge["permutation"]["p_two_sided"], 2 / 2**20)
        sampled = paired_inference([1] * 21, seed=3)
        self.assertEqual(sampled["permutation"]["draws"], 100_000)
        self.assertEqual(sampled, paired_inference([1] * 21, seed=3))
        self.assertGreater(sampled["permutation"]["p_two_sided"], 0)

    def test_heard_words_and_small_sample_guards(self):
        self.assertTrue(heard_word_match("I didn't like it.", "I didn’t [pause] like it."))
        self.assertFalse(heard_word_match("I like it.", "I, um, like it."))
        rows = rows_for(["a"])
        rows[0]["heard_word_match"] = False
        result = evaluate({"clips": rows})
        self.assertEqual(result["heard_word_mismatches_excluded"], [rows[0]["id"]])
        self.assertEqual(result["acoustic_cv"]["status"], "not enough voices")
        self.assertEqual(result["paired_scores"]["direct_audio"], {"status": "no paired high/low texts", "voices": 0})
        self.assertEqual(result["human_reference"]["features"]["pitch_sd_hz"][1][0], 59.49)
