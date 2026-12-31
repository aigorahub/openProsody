# Getting started

Use the [openProsody agent skill](agent-skill.md) to pick a study recipe,
preview its provider calls, and interpret the results. The skill runs
against the released CLI from any working directory.

```sh
npx skills add aigorahub/openProsody --skill openprosody
```

For direct CLI use, create a clean Python 3.12 through 3.14 environment
and install the pinned release. The built-in demo needs no API key and
writes a report with two sample clips under `runs/demo/`.

```sh
pip install openprosody==0.1.0
openprosody demo
```

To start your own study, copy a [recipe](simulation.md) and preview it
first so you can review the plan hash and maximum request count before
approving any paid calls.

```sh
openprosody init minimal_pairs study.yaml
openprosody dry-run study.yaml
```

You can inspect manifests, compare endpoints, and run speaker-grouped
statistics in [Python](python.md) or [R](r.md). The
[web lab](https://openprosody.aigora.ai) plays the example clips and runs
short comparisons with your own provider key.
