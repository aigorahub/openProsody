# Tag voices with a decision rubric

Install `openprosody==0.1.0`. Use the packaged demo to inspect the cached
score outputs and preview a new tag plan.

```sh
openprosody demo
set -- runs/demo/audio/*.wav
openprosody analyze decisions "$1" --output tags.json --dry-run
```

Live audio tagging calls `POST /v1beta/decisions` with `gemini-decision-2`
and sends the complete rubric as a batch for each input arm, binding all
questions to the exact request cache key. Yes/no items report both
probabilities, choice items use the rubric labels, and ordered score
items map zero-based provider positions onto a one-based scale.

Run audio-direct, plain transcript, heard marks, and all marks as
separate arms, and pass `dialogue_manifest.json` via `--turns` to score
an aligned conversation with all overlapping speakers retained in the
membership list. When calibrating probabilities, place every constituent
speaker strictly in either the fit set or the test set, compare held-out
Brier score and log loss for each arm and question, and retain the raw
PMF alongside the calibrated values.

To export ratings for `sensBayes`, pass
`--soft-pmfs ratings.json --product Sample` (and `--question-id` if the
rubric contains more than one ordered item) so every product row shares
one scale. The standalone file carries the product, probabilities
normalized within `1e-12`, weight, and optional subject ID, while the
audit lists the question, source mass, and missing levels. Compare any
weighted fit against a human-only baseline at `weight = 0`.
