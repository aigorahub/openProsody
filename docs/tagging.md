# Transcribe, extract evidence, and tag voices

Use the `transcript`, `evidence`, and `decisions` modes of `analyze`. Each supports a dry run and the same plan confirmation
as speech generation. Run them separately so the saved transcript can
be used with several rubrics.

The transcript stage produces segments with sample offsets and speaker
labels. It processes 600-second windows and supplies up to 300 seconds
of introductory speaker context. The evidence stage selects a segment
and an explicit half-open token interval. It checks the cited words
against that interval, retains the source annotation, and counts rejected
spans in `dropped_findings_count`.

The decision stage uses `gemini-decision-2` at `POST /v1beta/decisions`.
An audio-direct arm hears the WAV. The three text arms use the same
transcript with no marks, heard marks, or all marks. A request includes
the complete rubric. A custom rubric can define yes/no, choice, and
ordered scores. Ordered levels use one-based indices in the output.

This example rubric asks about audible hesitation.

```yaml
audible_hesitation:
  type: yes_no
  instructions: Does the speaker pause or restart a phrase before answering?
```

Include `--transcript` for the text arms. Use `--turns` with a matching
scene manifest to tag turn ranges. A calibration file maps arm and
question IDs to `fit` and `test` arrays containing `pmf`, zero-based
`observed_index`, and constituent `speaker_ids` or a single `speaker_id`.
The split must keep every speaker on one side. The run records raw and
calibrated PMFs and held-out Brier score and log loss.

For sensBayes, export a single ordered question using
`--soft-pmfs ratings.json --product Sample`. If the rubric has more than
one ordered item, also supply `--question-id`. The standalone rows give
the product, one PMF on a common scale, weight, and optional subject ID.
The audit gives the question, source mass, and missing levels. Use
`weight = 0` for a human-only comparison.
