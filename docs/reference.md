# API and schema reference

| CLI command | Inputs and effect |
| --- | --- |
| `demo` | Writes a packaged replay, report, and scores locally. |
| `init` | Copies one packaged YAML recipe into a new file. |
| `dry-run` | Resolves the recipe and prints the plan hash and maximum request count. |
| `run` | Runs an approved clip plan. Writes `manifest.json` and hashed WAV paths. |
| `dialogue` | Runs an approved scene plan and writes the WAV, turn data, and RTTM. |
| `eval` | Writes `evaluation.json` from a clip manifest. |
| `report` | Writes local HTML and refreshes `evaluation.json`. |
| `analyze` | Runs transcript, evidence, or decision analysis with an explicit output path. |
| `ui` | Opens the optional dashboard on loopback. |

Pass the same recipe, provider selection, output path, and retry settings
to preview and execution, adding `--plan-hash` and `--yes` once the plan
is approved. Under `--offline`, any missing paid response exits with a
nonzero status because each cache key binds the exact request bytes and
settings.

## Recipe fields

A clip recipe requires `schema_version: 1`, `name`, `question`,
`languages`, `texts`, `voices`, `deliveries`, and `output.dir`, with
optional `seed`, `max_retries`, `max_retakes`, `recording`, `transforms`,
`scorers`, and `extractors`. Voice entries specify `provider`, `model`,
and `voice_id`, plus `language` when pairing language-tagged texts.

Comment CSV and JSON rows require `id`, `topic`, and `text`, and accept
optional `language`, `dialect`, `liking_score`, `expected`, and `control`.
Expected labels resolve in order from a matching `label_overrides` entry,
then the text or comment row (including a mapped liking score), and
finally the delivery default. Rows marked `control: true` stay out of
labeled accuracy tests.

A scene recipe sets `kind: dialogue` with a `participants` list, a
`turns` list, and one recording configuration. Each turn specifies a
speaker ID, turn ID, text, direction, and optional pause or overlap in
milliseconds.

## Outputs and Python entry points

Clip manifests carry `schema_version: 1`, `clips`, `plan_hash`, and
`paid_calls`. Each clip records `expected`, `condition`, `speaker_ids`,
`target_speaker`, the audio hash and path, and all scorer and acoustic
fields. Evaluation JSON stores grouped metrics, strata, and separate
clean and degraded checks, while dialogue manifests store turn ranges in
samples alongside every overlapping speaker ID.

In Python, call `openprosody.workflow.resolve_run()` to build a plan,
`openprosody.workflow.run_confirmed()` to execute an approved hash,
`openprosody.eval.evaluate()` to score a manifest, and
`openprosody.analysis.tokens.views()` to build the three transcript views.
