# Simulate delivery, recording conditions, and conversations

Use identical text and paired speakers to isolate delivery. Select a pattern
that changes the variable in your research question.

| Pattern | Use |
| --- | --- |
| `minimal_pairs` | Compare opposite deliveries of the same words. |
| `negation_hedging` | Test a negation or polite hedge against delivery. |
| `involvement_ladder` | Vary the intensity of the requested delivery. |
| `cross_dialect` | Compare dialect groups and check transfer. |
| `noise_crosstalk` | Compare clean and degraded takes or overlapping speech. |
| `real_comments` | Measure recorded comments or run a labeled comment table. |
| `interview_simulation` | Schedule interviewer and respondent turns. |
| `focus_group_simulation` | Schedule moderator turns and participant overlap. |
| `social_conversation` | Schedule brief replies and interruptions. |

Inspect a scene before requesting speech. This preview works offline with the
installed CLI.

```sh
openprosody init focus_group_simulation scene.yaml
openprosody dry-run scene.yaml --offline
```

To render a local benchmark end to end, start in an empty folder with
`openprosody==0.1.0` installed. This example takes one public sample from
the packaged demo and renders studio and phone versions from the same dry
clip. It checks the plan even though every step is local.

```sh
openprosody demo
openprosody init minimal_pairs local.yaml
python - <<'PY'
import json
from pathlib import Path
import shutil
import yaml

demo = Path("runs/demo")
take = json.loads((demo / "manifest.json").read_text())["clips"][0]
source = Path("local.yaml")
recipe = yaml.safe_load(source.read_text())
recipe["voices"] = [{"provider": "local", "model": "wav", "voice_id": "sample", "language": "en-US"}]
recipe["default_tts_provider"] = "local"
recipe["deliveries"] = recipe["deliveries"][:1]
recipe["scorers"] = []
recipe["local_audio"] = "wavs"
recipe["recording"] = ["studio", {"preset": "phone_call", "intensity": "medium"}]
name = "~".join((recipe["texts"][0]["id"], "sample", recipe["deliveries"][0]["id"]))
Path("wavs").mkdir()
shutil.copyfile(demo / take["audio"], Path("wavs") / (name + ".wav"))
source.write_text(yaml.safe_dump(recipe))
PY
openprosody dry-run local.yaml --offline > plan.json
PLAN_SHA=$(python -c 'import json; print(json.load(open("plan.json"))["plan_hash"])')
openprosody run local.yaml --offline --yes --plan-hash "$PLAN_SHA"
openprosody report runs/minimal_pairs/manifest.json
```

The four presets are `studio`, `laptop_kitchen`, `phone_call`, and
`focus_group_table`. Each preset accepts `light`, `medium`, or `heavy`
intensity as well as explicit DSP settings, with `studio` as the
low-interference baseline.

Audio rendering follows the physical signal chain in order: dry takes
pass through distance, delay, and room response; room noise, babble, and
impulses enter before microphone EQ; microphone self-noise and mains hum
enter before preamp or automatic gain control; and saturation precedes
the optional telephone band, downsampling, quantization, and packet loss.
Gain stays fixed against the shared speech reference, and keeping one dry
take per delivery ensures recording effects never alter the underlying
performance.

For a multi-speaker scene, run `openprosody dialogue` with the recipe
path and approved plan hash, just as with a clip run. It writes a 24 kHz
WAV, `dialogue_manifest.json`, `turns.csv`, and `diarization.rttm`,
honoring each turn's pause or overlap in milliseconds. Supply external
babble WAVs from speakers outside the study (or rely on the seeded bed in
the focus-group preset), and supply local participant WAVs named by turn
ID whenever you want to render without a speech service.
