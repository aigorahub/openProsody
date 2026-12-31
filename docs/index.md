# Getting started

Use the [openProsody agent skill](agent-skill.md) to choose a recipe, preview
its calls, and interpret the results. The skill uses the released CLI from
any working directory.

```sh
npx skills add aigorahub/openProsody --skill openprosody
```

For direct use, create a clean Python 3.12 to 3.14 environment and install
the pinned release. The demo runs without a key. It writes a report and
two sample clips under `runs/demo/`.

```sh
pip install openprosody==0.1.0
openprosody demo
```

Start a separate study by copying a [recipe](simulation.md), then preview
its settings. The preview prints a plan hash and the maximum request count.
Approve that plan before running paid calls.

```sh
openprosody init minimal_pairs study.yaml
openprosody dry-run study.yaml
```

Use [Python](python.md) or [R](r.md) to inspect the manifest, compare
endpoints, and calculate grouped results. Use the
[web lab](https://openprosody.aigora.ai) to listen to the examples or
make a short comparison with your own provider key.
