# openProsody

openProsody designs, simulates, and evaluates voice studies for consumer,
behavioral, and sensory research. Use the agent skill to choose an
experiment, preview its provider calls, and interpret the results.

```sh
npx skills add aigorahub/openProsody --skill openprosody
```

Use Python 3.12 to 3.14 for the CLI. The demo runs with bundled synthetic
audio and cached scores. It needs no provider key.

```sh
pip install openprosody==0.1.0
openprosody demo
```

Start a study with one of nine recipes. The CLI can synthesize paired
deliveries, model microphone and room effects, render multi-speaker
scenes, and analyze recordings. Python and R support speaker-grouped
evaluation. The web lab plays the examples and runs short comparisons
using your own provider key.

[Documentation](https://aigorahub.github.io/openProsody/) ·
[Agent skill](skills/openprosody/SKILL.md) ·
[Web lab](https://openprosody.aigora.ai) ·
[Contributing](CONTRIBUTING.md)

The core code uses the [MIT license](LICENSE). The
[sample audio terms](ASSETS_LICENSE.md) and optional feature packages
have separate terms.
