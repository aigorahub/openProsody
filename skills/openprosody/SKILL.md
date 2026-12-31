---
name: openprosody
description: Plan, simulate, score, and evaluate paired voice studies with the openProsody CLI. Use for prosody, accent, room effects, conversations, and decision tags.
---

# Run a voice study

Start with the research question. Decide what to vary and what to keep
fixed. For delivery, pair the same words within each voice. For recording
effects, render each condition from the same dry take.

In a clean Python 3.12 to 3.14 environment anywhere on disk, install
`pip install openprosody==0.1.0`. You can also use
`uvx --from openprosody==0.1.0 openprosody` as the launcher and append
the desired subcommand. The demo uses the bundled recording and scoring
cache without provider calls.

```sh
openprosody demo
openprosody init minimal_pairs study.yaml
openprosody dry-run study.yaml
openprosody report runs/demo/manifest.json
```

Choose a pattern below and preview the recipe. Check the planned calls,
retry and retake limits, and the plan SHA256. Ask the operator to approve
that exact plan before making paid calls. Then use the CLI's `run`
subcommand with the same recipe, selection flags, and hash. Use
`--offline` for local rendering or saved responses. A changed plan
needs a new preview and approval.

Read the report with the study question in view. Keep speaker groups
intact, inspect failed word matches, and use human reference values as
context. Treat model scores as estimates.

| Task | Guide |
| --- | --- |
| Pick a clip or scene recipe and render audio. | [Simulation](references/simulate.md) |
| Transcribe, extract quotes, or measure acoustics. | [Analysis](references/analyze.md) |
| Add decision tags or export probabilities. | [Tagging](references/tag.md) |
| Read manifests and evaluate in R. | [R analysis](references/r-analysis.md) |
| Set up a provider or local plugin. | [Models](references/models.md) |
