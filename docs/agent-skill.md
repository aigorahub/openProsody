# Agent skill guide

The [skill entry point](https://github.com/aigorahub/openProsody/tree/v0.2.0/skills/openprosody)
routes a study to five task guides and walks an AI coding assistant
through the installed CLI. You do not need a local clone of the
repository to run the demo, preview a recipe, process local files, or
generate a report.

1. State the research question and decide what changes between paired clips.
2. Select a recipe and list the expected files, provider calls, and labels.
3. Install the matching release in a separate environment and replay the demo.
4. Preview the study, record the exact plan hash, and confirm the request cap.
5. Run that approved plan, check failures and cache misses, and report the evidence.

Before any paid calls run, the operator receives the plan hash and an
upper bound that includes retries and retakes. If a recipe, source file,
rubric, plugin, or provider selection changes, run a fresh preview. For
offline work, point the CLI at a matching cache or local WAV files.

The five reference guides cover specific parts of the workflow:
`simulate` for rooms and scenes, `analyze` for acoustics and evidence
spans, `tag` for rubrics and calibrated probabilities, `r-analysis` for
grouped evaluation in R, and `models` for provider and plugin setup.
Release CI runs every shell example in these guides against both the
installed wheel and the source distribution.
