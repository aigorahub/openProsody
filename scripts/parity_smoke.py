"""Compare the installed R package against Python on the same held-out scores."""

from __future__ import annotations

import argparse
import json
import math
from fractions import Fraction
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from openprosody.eval import _diagnostics, acoustic_cv, evaluate, paired_inference, speaker_folds

ROOT = Path(__file__).resolve().parents[1]


def rows() -> list[dict]:
    result = []
    for index in range(8):
        voice = f"voice-{index}"
        for label in ("low", "high"):
            high = label == "high"
            result.append({
                "id": f"{voice}-{label}", "target_speaker": voice,
                "speaker_ids": [voice, "voice-1"] if index == 0 and high else [voice],
                "acoustics": {"duration_s": index / 10 + 0.6, "pitch_sd_hz": 20 + index * 3 + int(high) * 7,
                              "intensity_range_dbfs": 1 + (index * 2 + int(high)) % 9},
                "expected": label, "text_id": "sample",
                "engine": "gemini" if index % 2 else "elevenlabs",
                "condition": "clean" if index % 3 else "room",
                "scores": {"direct_audio": {"p_high": (0.82 if high else 0.15) - index / 30}},
            })
    return result


def compare(expected, actual, path="result"):
    if isinstance(expected, dict):
        assert isinstance(actual, dict) and expected.keys() == actual.keys(), path
        for key, value in expected.items():
            compare(value, actual[key], f"{path}.{key}")
    elif isinstance(expected, (list, tuple)):
        assert isinstance(actual, list) and len(expected) == len(actual), path
        for i, (left, right) in enumerate(zip(expected, actual, strict=True)):
            compare(left, right, f"{path}[{i}]")
    elif isinstance(expected, (int, float)):
        assert isinstance(actual, (int, float)) and math.isclose(expected, actual, abs_tol=1e-12, rel_tol=0), (
            path, expected, actual
        )
    else:
        assert expected == actual, (path, expected, actual)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rscript", default="Rscript")
    args = parser.parse_args()
    clips = rows()
    cv, predictions = acoustic_cv(clips)
    tests = [
        ["0.1", "0.2", "0.3", "0.4"],
        ["1", "1", "1", "4.16e-17"],
        ["0.30000000000000004", "-0.1", "-0.2", "0.45", "-0.45", "0.002"],
        ["0.3"] * 20,
        [[1, 0, 0], [1, 1, 0], [-1, -1, -1], [-0.4, -0.4, -0.4]],
        [0.1 + 0.2, -0.1, -0.2, 0.45],
    ]
    exact = []
    for differences in tests:
        def average(value):
            group = value if isinstance(value, list) else [value]
            return sum((Fraction(str(item)) for item in group), Fraction()) / len(group)

        paired = paired_inference([average(value) for value in differences])
        permutation, sign = paired["permutation"], paired["sign_test"]
        exact.append({
            "p": permutation["p_two_sided"], "draws": permutation["draws"],
            "lower": permutation["no_ties_lower_bound"],
            "sign": {"wins": paired["voice_wins"], "losses": paired["voice_losses"],
                     "ties": paired["voice_ties"], "p_two_sided": sign["p_two_sided"]},
        })
    expected = {
        "folds": [{"train": train, "test": test} for train, test in speaker_folds(clips)],
        "auc": cv["auc"], "exact": exact, "confounding": _diagnostics(clips, predictions)["strata"],
        "sousa": evaluate({"clips": []})["human_reference"],
    }
    with TemporaryDirectory(prefix="openprosody-parity-") as directory:
        fixture, output = (Path(directory) / filename for filename in ("fixture.json", "results.json"))
        fixture.write_text(json.dumps({
            "clips": clips,
            "predictions": [float(x) if math.isfinite(x) else None for x in predictions],
            "contrasts": tests,
        }))
        subprocess.run([args.rscript, str(ROOT / "tests/python_r_parity.R"), str(fixture), str(output)], check=True)
        actual = json.loads(output.read_text())
    r_mc = actual.pop("mc")
    python_mc = paired_inference([1.0] * 21, seed=17)["permutation"]
    for count, probability in [(r_mc["draws"], r_mc["p"]), (python_mc["draws"], python_mc["p_two_sided"])]:
        assert count == 100000 and 1 / (count + 1) <= probability < 0.001
    compare(expected, actual)
    for index, probability in ((-2, 0.875), (-1, 0.5)):
        assert actual["exact"][index]["p"] == exact[index]["p"] == probability
    print("Python and R matched folds, overlap purge, shared OOF AUC, exact swaps through n=20, sign tests, Spearman, and Sousa context within 1e-12.")
    print("Both seeded n=21 Monte Carlo checks satisfied their separate bounds.")


if __name__ == "__main__":
    main()
