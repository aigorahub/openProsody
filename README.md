# openProsody

openProsody is an open voice study harness for consumer, behavioral, and
sensory research. Spoken responses carry pitch, pausing, emphasis, and
hesitation that plain text transcripts miss, yet testing voice tools on
human recordings is slow, raises privacy and GDPR obligations, and
confounds wording with vocal delivery. openProsody lets you simulate
controlled speech, room and microphone effects, and multi-speaker
conversations, then evaluate acoustic and AI models in Python or R before
collecting human data.

[Documentation](https://aigorahub.github.io/openProsody/) ·
[Web lab](https://openprosody.aigora.ai) ·
[Agent skill](skills/openprosody/SKILL.md) ·
[Contributing](CONTRIBUTING.md)

## Try it in your browser

Open the [web lab](https://openprosody.aigora.ai) to listen to a minimal
pair where the same voice speaks the same sentence two ways, and compare
how audio-direct and transcript models score each clip without installing
anything or supplying a key. You can also compare up to five accents side
by side or test your own sentence using your own Google or ElevenLabs API
key. Keys stay in browser memory and go directly from your browser to the
selected provider.

## Quick start

### Install the agent skill

If you work with an AI coding assistant, install the skill so your
assistant can help pick a study recipe, preview provider calls before
spending, run local or cached pipelines, and interpret the report.

```sh
npx skills add aigorahub/openProsody --skill openprosody
```

### Run the Python CLI

The CLI supports Python 3.12 through 3.14. The built-in demo runs offline
on bundled synthetic audio and cached scores without an API key, writing a
local HTML report and manifest under `runs/demo/`.

```sh
pip install openprosody==0.1.0
openprosody demo
```

To start your own study, copy one of the packaged recipes and preview it
first. Every preview prints a plan hash and maximum call count (including
retries and retakes) that you approve before any paid calls run.

```sh
openprosody init minimal_pairs study.yaml
openprosody dry-run study.yaml
```

### Analyze results in R

The native MIT-licensed R package reads run manifests, multi-speaker
turns, and Praat TextGrid files, and computes speaker-grouped statistics
without requiring Python for statistical analysis.

```r
remotes::install_github("aigorahub/openProsody", subdir = "r", ref = "v0.1.0")
library(openprosody)

clips <- read_openprosody_clips("runs/demo")
labels <- vapply(clips, function(clip) clip$expected, character(1))
scores <- vapply(clips, function(clip) clip$scores$direct_audio$p_high, numeric(1))
openprosody_auc(labels, scores)
```

## Study recipes

Every recipe is a single YAML file that you can copy and edit.

| Recipe | Type | Research question |
| --- | --- | --- |
| `minimal_pairs` | Clips | Can scores separate opposite vocal deliveries of identical words? |
| `negation_hedging` | Clips | Do negation and polite hedging change how models order delivery? |
| `involvement_ladder` | Clips | How does vocal intensity shift across low- and high-involvement topics? |
| `cross_dialect` | Clips | Does a model trained on one dialect transfer to another dialect? |
| `noise_crosstalk` | Clips | How do background noise and overlapping speakers change scores? |
| `real_comments` | Clips | Which scorers agree with labels in an externally supplied comment table? |
| `interview_simulation` | Scene | How does a follow-up question change expressed preference in an interview? |
| `focus_group_simulation` | Scene | How does a group qualify an initial reaction as other speakers join? |
| `social_conversation` | Scene | How do shared activity and interruptions change conversational timing? |

## Simulation, analysis, and guardrails

Recording presets (`studio`, `laptop_kitchen`, `phone_call`, and
`focus_group_table`, each at `light`, `medium`, or `heavy` intensity)
render from shared dry takes along a physical signal chain: distance and
room reverberation, calibrated room noise, babble, HVAC rumble, and
impulses, microphone EQ and mains hum, fixed preamp or automatic gain
control, saturation, optional telephony downsampling, and packet loss.
Multi-speaker scenes export a 24 kHz WAV alongside `dialogue_manifest.json`,
`turns.csv`, and `diarization.rttm`.

For analysis, core signal measurements run locally with NumPy and SciPy,
and optional extras add Praat-Parselmouth, openSMILE eGeMAPS, a pinned
local XLS-R emotion model, or a loopback Streamlit dashboard. The
`analyze` command also supports windowed transcription with typed token
views (`plain`, `heard_marks_only`, and `all_marks`), token-verified
evidence extraction, closed-set probability tagging via Gemini Decisions,
speaker-disjoint calibration, and soft-PMF export for `sensBayes`.

Built-in evaluation guardrails enforce speaker-held-out cross-validation
that excludes every overlapping speaker from training, exact voice-level
paired permutation tests through 20 voices (with seeded Monte Carlo above
20), separate ungrouped leakage diagnostics, clean versus degraded
heard-word checks, and published human acoustic reference values from
Sousa et al. (2026).

## Open and local models

Alongside Gemini and ElevenLabs, openProsody works with local WAV folders
(`provider: local`, skipping remote scoring unless you pass
`--score-local`) and operator-registered OpenAI-compatible servers or
Python/command plugins configured via `OPENPROSODY_PROFILES`. Recipes can
select registered profile or plugin IDs only. Any change to resolved run
settings or adapter identity changes the plan hash (requiring a fresh
preview), and changes to an adapter or request input invalidate the
affected stage cache keys.

## Documentation and licensing

Read the [full documentation](https://aigorahub.github.io/openProsody/)
for guides on simulation, decision tagging, Python and R analysis, local
models, methodology, and GDPR data flow, or see [CITATION.cff](CITATION.cff)
for citation details.

The core Python, R, and web code is released under the
[MIT license](LICENSE). The bundled sample audio, transcripts, and scores
under `web/examples/` carry separate [sample asset terms](ASSETS_LICENSE.md),
and optional extras such as `parselmouth` (GPLv3) and `opensmile`
(audEERING Research License) keep their upstream licenses.
