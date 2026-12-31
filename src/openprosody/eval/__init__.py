"""Speaker-grouped evaluation and paired statistical tests."""

from __future__ import annotations

import json
from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
from math import lcm
from importlib.resources import files
from itertools import combinations

import numpy as np
from scipy.stats import binomtest, spearmanr
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ..analysis import tokens


FEATURES = (
    "duration_s", "rms_dbfs", "intensity_range_dbfs", "pitch_min_hz", "pitch_max_hz", "pitch_sd_hz",
)


def heard_word_match(script: str, transcript: str) -> bool:
    return tokens.heard_word_match(script, transcript)


def speaker_folds(rows: list[dict]):
    """Put each target speaker in test once and purge any speaker in its test audio."""
    for group in sorted({row["target_speaker"] for row in rows}):
        test = [index for index, row in enumerate(rows) if row["target_speaker"] == group]
        forbidden = {speaker for index in test for speaker in rows[index]["speaker_ids"]}
        train = [
            index for index, row in enumerate(rows)
            if forbidden.isdisjoint(row["speaker_ids"])
        ]
        yield train, test


def _matrix(rows: list[dict]) -> np.ndarray:
    return np.array([[row["acoustics"].get(name) for name in FEATURES] for row in rows], dtype=float)


def _labels(rows: list[dict]) -> np.ndarray:
    if any(row.get("expected") not in ("high", "low") for row in rows):
        raise ValueError("Evaluation requires expected high or low labels for every included clip")
    return np.array([row["expected"] == "high" for row in rows], dtype=int)


def _estimator(model: str):
    classifier = (
        LogisticRegression(max_iter=1000) if model == "logistic"
        else RandomForestClassifier(n_estimators=50, min_samples_leaf=2, random_state=0)
    )
    return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(), classifier)


def _predict_cv(rows: list[dict], model: str, folds) -> np.ndarray:
    matrix, y = _matrix(rows), _labels(rows)
    predictions = np.full(len(rows), np.nan)
    for train, test in folds:
        if len(train) and len(np.unique(y[train])) == 2:
            estimator = _estimator(model)
            estimator.fit(matrix[train], y[train])
            predictions[test] = estimator.predict_proba(matrix[test])[:, 1]
    return predictions


def _metric(labels: np.ndarray, predictions: np.ndarray) -> dict:
    valid = np.isfinite(predictions)
    auc = None
    if len(np.unique(labels[valid])) == 2:
        auc = float(roc_auc_score(labels[valid], predictions[valid]))
    return {"n": int(valid.sum()), "auc": auc}


def acoustic_cv(rows: list[dict], *, ungrouped: bool = False, seed: int = 0) -> tuple[dict, np.ndarray]:
    y = _labels(rows)
    if len({row["target_speaker"] for row in rows}) < 2:
        return {"status": "not enough voices", "n": 0, "auc": None}, np.full(len(rows), np.nan)
    if ungrouped:
        counts = np.bincount(y, minlength=2)
        n_splits = min(5, int(counts.min()))
        if n_splits < 2:
            return {"status": "not enough labeled clips", "n": 0, "auc": None}, np.full(len(rows), np.nan)
        folds = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=seed % 2**32).split(np.zeros(len(y)), y)
    else:
        folds = speaker_folds(rows)
    predictions = _predict_cv(rows, "logistic", folds)
    return {
        "method": "ungrouped leakage diagnostic" if ungrouped else "speaker LOSO with overlap exclusion",
        **_metric(y, predictions),
    }, predictions


def transfer(source: list[dict], target: list[dict]) -> dict:
    source_y = _labels(source)
    if len({row["target_speaker"] for row in source}) < 2 or len(np.unique(source_y)) < 2:
        return {"status": "not enough voices or labels in source"}
    candidates = {}
    for model in ("logistic", "random_forest"):
        candidates[model] = _metric(
            source_y, _predict_cv(source, model, speaker_folds(source))
        )["auc"]
    eligible = [model for model, auc in candidates.items() if auc is not None]
    if not eligible:
        return {"status": "not enough source folds with both labels"}
    model = max(eligible, key=candidates.__getitem__)
    estimator = _estimator(model)
    estimator.fit(_matrix(source), source_y)
    prediction = estimator.predict_proba(_matrix(target))[:, 1]
    source_speakers = {speaker for row in source for speaker in row["speaker_ids"]}
    seen = np.array([bool(source_speakers.intersection(row["speaker_ids"])) for row in target])
    target_y = _labels(target)
    return {
        "model": model, "source_loso_auc": candidates,
        "shared_speakers": sorted(source_speakers.intersection(
            speaker for row in target for speaker in row["speaker_ids"]
        )),
        "all_target": _metric(target_y, prediction),
        "held_out_voice_target": _metric(target_y[~seen], prediction[~seen]),
    }


TIE_TOLERANCE = Fraction(1, 10**12)


def _fraction(value: float | int | str | Decimal | Fraction) -> Fraction:
    if isinstance(value, float):
        value = str(value)
    try:
        return Fraction(value)
    except (OverflowError, ValueError):
        raise ValueError("Paired differences must be finite") from None


def _contrast(values: list[Fraction]) -> Fraction:
    return sum(values, Fraction()) / len(values)


def paired_inference(differences: list[float | int | str | Decimal | Fraction], *, seed: int = 0) -> dict:
    """Use one average high-minus-low contrast per independent voice."""
    n = len(differences)
    fractions = [_fraction(value) for value in differences]
    fractions = [value if abs(value) > TIE_TOLERANCE else Fraction() for value in fractions]
    values = np.asarray(fractions, dtype=float)
    if n < 4:
        return {"status": "not enough voices", "voices": n}
    observed = abs(float(values.sum()))
    threshold = observed - 1e-12 * float(np.abs(values).sum())
    wins = int(np.sum(values > 0))
    losses = int(np.sum(values < 0))
    result = {
        "voices": n, "statistic": "mean high-minus-low score across voices",
        "observed_mean_difference": float(values.mean()),
        "voice_wins": wins, "voice_losses": losses, "voice_ties": n - wins - losses,
        "sign_test": {"ties": "excluded", "p_two_sided": binomtest(wins, wins + losses).pvalue if wins + losses else 1.0},
    }
    if n <= 20:
        # Keep repeating voice averages exact by sharing an integer denominator.
        denominator = lcm(*(value.denominator for value in fractions))
        weights = [value.numerator * (denominator // value.denominator) for value in fractions]
        total = sum(weights)
        limit = abs(total)
        extreme = 1
        for step in range(1, 1 << n):
            index = (step & -step).bit_length() - 1
            total -= 2 * weights[index]
            weights[index] = -weights[index]
            extreme += abs(total) >= limit
        result["permutation"] = {
            "method": "exact two-sided within-voice swaps", "draws": 1 << n,
            "p_two_sided": int(extreme) / (1 << n), "no_ties_lower_bound": 2 / (1 << n),
        }
    else:
        draws = 100_000
        rng = np.random.default_rng(seed % 2**64)
        extreme = 0
        for start in range(0, draws, 1000):
            size = min(1000, draws - start)
            signs = rng.integers(0, 2, size=(size, n), dtype=np.int8) * 2 - 1
            extreme += int(np.count_nonzero(np.abs(signs @ values) >= threshold))
        result["permutation"] = {
            "method": "seeded Monte Carlo two-sided within-voice swaps",
            "draws": draws, "seed": seed, "p_two_sided": (extreme + 1) / (draws + 1),
        }
    return result


def _probabilities(row: dict) -> dict[str, float]:
    return {
        name: value["p_high"] for name, value in row.get("scores", {}).items()
        if isinstance(value, dict) and type(value.get("p_high")) in (float, int) and 0 <= value["p_high"] <= 1
    }


def _paired_scores(rows: list[dict], seed: int) -> dict:
    pairs = defaultdict(lambda: defaultdict(list))
    methods = set()
    for row in rows:
        probabilities = _probabilities(row)
        methods.update(probabilities)
        for method, score in probabilities.items():
            key = (method, row["target_speaker"], row["text_id"], row.get("language"),
                   row.get("level"), row["condition"])
            pairs[key][row["expected"]].append(_fraction(score))
    voices = defaultdict(lambda: defaultdict(list))
    for key, outcomes in pairs.items():
        if "high" in outcomes and "low" in outcomes:
            voices[key[0]][key[1]].append(_contrast(outcomes["high"]) - _contrast(outcomes["low"]))
    return {
        method: paired_inference([_contrast(items) for items in voices[method].values()], seed=seed)
        if voices[method] else {"status": "no paired high/low texts", "voices": 0}
        for method in sorted(methods)
    }


def _diagnostics(rows: list[dict], classical: np.ndarray) -> dict:
    strata = defaultdict(lambda: defaultdict(list))
    for row, acoustic_score in zip(rows, classical, strict=True):
        scores = _probabilities(row)
        if np.isfinite(acoustic_score):
            scores["classical_loso"] = float(acoustic_score)
        endpoint = int(row["expected"] == "high")
        for score_name, probability in scores.items():
            error = abs(probability - endpoint)
            for feature in ("intensity_range_dbfs", "pitch_sd_hz"):
                value = row["acoustics"].get(feature)
                if value is None:
                    continue
                for key in ("pooled", f"engine/{row['engine']}", f"condition/{row['condition']}"):
                    strata[key][f"{score_name}/{feature}"].append((value, error))
    return {
        "note": "Descriptive only. Clips from the same voice are dependent. No adjustment for multiple tests.",
        "strata": {
            group: {
                name: {
                    "n": len(pairs),
                    "rho": float(spearmanr(*zip(*pairs)).statistic)
                    if len(pairs) >= 3 and all(len(set(column)) > 1 for column in zip(*pairs)) else None,
                }
                for name, pairs in measures.items()
            }
            for group, measures in strata.items()
        },
    }


def _scorer_metrics(rows: list[dict]) -> dict:
    methods = sorted({name for row in rows for name in _probabilities(row)})
    return {
        name: _metric(_labels(rows), np.asarray([
            _probabilities(row).get(name, np.nan) for row in rows
        ]))
        for name in methods
    }


def _clean_to_degraded(rows: list[dict]) -> dict:
    clean = [row for row in rows if row["condition"] == "clean"]
    groups = defaultdict(list)
    for row in rows:
        if row["condition"] != "clean":
            groups[row["condition"]].append(row)
    result = {}
    for condition, targets in groups.items():
        predictions = np.full(len(targets), np.nan)
        for target_speaker in sorted({row["target_speaker"] for row in targets}):
            test = [i for i, row in enumerate(targets) if row["target_speaker"] == target_speaker]
            excluded = {speaker for index in test for speaker in targets[index]["speaker_ids"]}
            train = [row for row in clean if excluded.isdisjoint(row["speaker_ids"])]
            labels = _labels(train)
            if len(np.unique(labels)) < 2:
                continue
            fit = _estimator("logistic")
            fit.fit(_matrix(train), labels)
            predictions[test] = fit.predict_proba(_matrix([targets[i] for i in test]))[:, 1]
        result[condition] = _metric(_labels(targets), predictions)
    return result


def evaluate(manifest: dict, *, ungrouped: bool = False) -> dict:
    controls = [row for row in manifest["clips"] if row.get("control")]
    observed = [tokens.parse(row["transcript"]) for row in controls if row.get("transcript")]
    all_rows = [row for row in manifest["clips"] if not row.get("control")]
    _labels(all_rows)
    mismatches = [row["id"] for row in all_rows if row.get("heard_word_match") is False]
    rows = [row for row in all_rows if row.get("heard_word_match") is not False]
    seed = manifest.get("seed", 0)
    cv, predictions = acoustic_cv(rows)
    by_language = defaultdict(list)
    for row in rows:
        by_language[row.get("language") or "unspecified"].append(row)
    transfers = {}
    for left, right in combinations(sorted(by_language), 2):
        if left.split("-")[0] != right.split("-")[0]:
            continue
        for src, dst in [(left, right), (right, left)]:
            transfers[f"{src} -> {dst}"] = transfer(by_language[src], by_language[dst])
    strata = defaultdict(list)
    for row in rows:
        strata[(row["condition"], row.get("level"))].append(row)
    result = {
        "neutral_baseline": {
            "clips": len(controls), "transcribed": len(observed),
            "with_cues": sum(any((token.kind in ("heard", "judged", "mixed") or token.word is not None and token.word != token.raw) for token in parsed) for parsed in observed),
        },
        "scorer_auc": _scorer_metrics(rows),
        "condition_level_breakdowns": [
            {"condition": condition, "level": level, "clips": len(group), "scorer_auc": _scorer_metrics(group)}
            for (condition, level), group in sorted(strata.items(), key=lambda item: (item[0][0], item[0][1] or ""))
        ],
        "train_clean_test_degraded": _clean_to_degraded(rows),
        "degraded_transcript_word_match": {
            "checked": sum(row.get("degraded_transcript_word_match") is not None for row in all_rows),
            "matched": sum(row.get("degraded_transcript_word_match") is True for row in all_rows),
        },
        "clips_evaluated": len(rows), "heard_word_mismatches_excluded": mismatches,
        "heard_word_unverified": sum(row.get("heard_word_match") is None for row in rows),
        "acoustic_cv": cv, "paired_scores": _paired_scores(rows, seed),
        "cross_dialect": transfers, "confounding_diagnostics": _diagnostics(rows, predictions),
        "human_reference": json.loads(files("openprosody.eval").joinpath("sousa_table2.json").read_text()),
    }
    if ungrouped:
        result["ungrouped_diagnostic"] = acoustic_cv(rows, ungrouped=True, seed=seed)[0]
    return result
