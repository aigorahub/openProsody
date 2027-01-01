---
name: openprosody
description: Plan, simulate, score, and evaluate paired voice studies with the openProsody CLI. Use for prosody, accent, room effects, conversations, and decision tags.
---

# Run a voice study

Start with the research question and decide what varies while everything
else stays fixed. To test vocal delivery, pair identical words within each
voice; to test recording effects, render every condition from the same dry
take.

In a clean Python 3.12 through 3.14 environment anywhere on disk, install
`pip install openprosody==0.2.0` (or launch subcommands through
`uvx --from openprosody==0.2.0 openprosody`). The built-in demo replays
bundled audio and cached scores without making any provider calls.

```sh
openprosody demo
openprosody init minimal_pairs study.yaml
openprosody dry-run study.yaml
openprosody report runs/demo/manifest.json
```

Choose a pattern from the guides below and preview the recipe first.
Check the planned calls, retry and retake caps, and the plan SHA256, and
get the operator's approval on that exact plan before making paid calls.
Then run `openprosody run` with the same recipe, selection flags, and plan
hash. For local rendering or cached responses, pass `--offline` on both
`dry-run` and `run` so the preview hash matches. Any change to the plan
requires a fresh preview and approval.

Interpret the report in light of the study question: keep speaker groups
intact, inspect failed word matches, treat published human acoustic values
as reference context, and treat model scores as estimates.

| Task | Guide |
| --- | --- |
| Pick a clip or scene recipe and render audio. | [Simulation](references/simulate.md) |
| Transcribe, extract quotes, or measure acoustics. | [Analysis](references/analyze.md) |
| Add decision tags or export probabilities. | [Tagging](references/tag.md) |
| Read manifests and evaluate in R. | [R analysis](references/r-analysis.md) |
| Set up a provider or local plugin. | [Models](references/models.md) |
