# Agent skill guide

The [skill entry point](https://github.com/aigorahub/openProsody/tree/v0.1.0/skills/openprosody)
routes a study to five task guides. It gives the agent a procedure that
works with the installed CLI. The repository is unnecessary for a demo,
recipe preview, local run, or report.

1. State the question and choose what changes between paired clips.
2. Select a recipe and enumerate the expected files, provider calls, and labels.
3. Install the same release in a separate environment. Replay the demo.
4. Preview the study, record the exact plan hash, and confirm the request cap.
5. Run that plan, inspect failures and cache misses, and report the evidence.

For paid calls, the approver has the plan hash and an upper bound that
includes retries and retakes. If a recipe, source file, rubric, plugin,
or selection changes, preview again. For offline work, provide the
matching cache or select local WAVs.

Use `simulate` for rooms and scenes, `analyze` for acoustics and evidence
spans, and `tag` for rubrics and calibrated probabilities. Use `r-analysis`
for grouped evaluation and `models` for provider and plugin configuration. The release CI runs their CLI
examples with the installed wheel and source distribution.
