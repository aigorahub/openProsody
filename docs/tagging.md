# Transcribe, extract evidence, and tag voices

The `analyze` command has three modes: `transcript`, `evidence`, and
`decisions`. Each mode supports a dry run and the same plan confirmation
as speech generation, and you can run them separately so one saved
transcript can feed multiple rubrics.

The transcript stage outputs segments with sample offsets and speaker
labels, processing 600-second windows with up to 300 seconds of
introductory speaker context. The evidence stage selects a segment and an
explicit half-open token interval, checks the cited words against that
interval, retains the source annotation, and counts rejected spans in
`dropped_findings_count`.

The decision stage calls `gemini-decision-2` at `POST /v1beta/decisions`
with the full rubric. An audio-direct arm hears the WAV file, while three
text arms evaluate the same transcript with no marks, heard acoustic
marks, or all marks. Custom rubrics support yes/no, choice, and ordered
score questions, with ordered levels reported as one-based indices.

Here is an example rubric for audible hesitation.

```yaml
audible_hesitation:
  type: yes_no
  instructions: Does the speaker pause or restart a phrase before answering?
```

Pass `--transcript` to score the text arms, and pass `--turns` with a
matching scene manifest to tag individual turn ranges. A calibration file
maps arm and question IDs to `fit` and `test` arrays containing `pmf`,
zero-based `observed_index`, and constituent `speaker_ids` (or a single
`speaker_id`), keeping every speaker strictly on one side of the split.
The output stores both raw and calibrated PMFs together with held-out
Brier score and log loss.

To export ratings for `sensBayes`, select one ordered question with
`--soft-pmfs ratings.json --product Sample` (and add `--question-id` when
a rubric contains more than one ordered item). Each exported row lists
the product, one PMF on a common scale, a weight, and an optional subject
ID, while the audit records the question, source mass, and missing
levels. Set `weight = 0` for a human-only baseline comparison.
