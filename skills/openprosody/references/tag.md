# Tag voices with a decision rubric

Install `openprosody==0.1.0`. Use the packaged demo to inspect the cached
score outputs and preview a new tag plan.

```sh
openprosody demo
set -- runs/demo/audio/*.wav
openprosody analyze decisions "$1" --output tags.json --dry-run
```

Live audio tagging uses `POST /v1beta/decisions` with
`gemini-decision-2`. It sends a rubric as a batch for each input arm.
The cache binds all questions to the exact request. Yes/no reports both
probabilities, choice uses rubric labels, and ordered scores map
zero-based provider positions to a scale that starts at one.

Use audio-direct, plain transcript, heard marks, and all marks as
separate arms. Score an aligned conversation by passing its
`dialogue_manifest.json` with `--turns`. Include all overlapping speakers
in the membership list. For calibration, put every constituent speaker
in at most one of the fit and test sets. For each arm and question,
compare held-out Brier score and log loss. Keep the original PMF next
to the calibrated values.

For sensBayes, request `--soft-pmfs ratings.json --product Sample` in the
decision run. Select one ordered item with `--question-id` when the rubric
has multiple ordered questions. Every product row uses the same scale.
The standalone file carries product, probabilities, weight, and optional
subject ID. The audit names the question, input mass, and missing levels.
Probabilities are normalized within `1e-12`. Compare a weighted fit with
a human-only fit at `weight = 0`.
