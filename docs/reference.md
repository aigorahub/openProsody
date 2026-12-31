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

Use the same recipe, provider selection, output path, and retry settings
for preview and run. Set `--plan-hash` to the value from preview and
`--yes` after approval. A cache miss under `--offline` exits with a
nonzero status. The cache key binds the exact bytes and request settings.

## Recipe fields

A clip recipe has `schema_version: 1`, `name`, `question`, `languages`,
`texts`, `voices`, `deliveries`, and `output.dir`. You can set
`seed`, `max_retries`, `max_retakes`, `recording`, `transforms`,
`scorers`, and `extractors`. Voice rows use `provider`, `model`, and
`voice_id`. Set the voice language when pairing language-tagged texts.

Comment CSV and JSON rows require `id`, `topic`, and `text`. Optional fields
are `language`, `dialect`, `liking_score`, `expected`, and `control`.
The label comes from a matching `label_overrides` row, then the text or
comment label including a mapped score, then the delivery default.
`control: true` excludes the row from labeled tests.

A scene uses `kind: dialogue`, a participant list, a turns list, and
one recording configuration. Turn entries contain speaker and turn
IDs, text, direction, and optional pause or overlap milliseconds.

## Outputs and Python entry points

Clip manifests use `schema_version: 1` and include `clips`, `plan_hash`,
and `paid_calls`. A clip records `expected`, `condition`, `speaker_ids`,
`target_speaker`, the audio hash and path, and the scorer and acoustic
fields. Evaluation JSON records grouped metrics, strata, and separate
clean and degraded checks. A dialogue manifest stores turn ranges in
samples and all overlapping speaker IDs.

Use `openprosody.workflow.resolve_run()` for a plan and
`openprosody.workflow.run_confirmed()` for execution with a resolver
and an approved hash. Use `openprosody.eval.evaluate()` for assessment
and `openprosody.analysis.tokens.views()` for transcript views.
