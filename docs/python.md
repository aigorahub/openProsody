# Analyze prosody in Python

Use the manifest as the record of clips, labels, transforms, and scores.
The demo gives a small fixture for inspecting those records.

```python
import json
from pathlib import Path
from openprosody.eval import evaluate

manifest = json.loads(Path("runs/demo/manifest.json").read_text())
result = evaluate(manifest)
print(result["scorer_auc"])
print(result["paired_scores"])
```

Use `openprosody eval` for JSON and `openprosody report` for HTML plus JSON.
Use `--ungrouped` on evaluation to inspect the leakage diagnostic. The
default acoustic estimator uses speaker-held-out folds and excludes
overlapping speakers. A tiny demo illustrates the output format and has
too few voices for a study-level estimate.

The core extracts signal and speech-frame measurements with NumPy and
SciPy. For extra measurements install the relevant package extra:

| Extra | Measurements and terms |
| --- | --- |
| `parselmouth` | Praat pitch and intensity through Praat-Parselmouth, GPLv3. |
| `opensmile` | eGeMAPS, under the audEERING Research License. Commercial use requires separate terms. |
| `wav2vec2` | Local XLS-R emotion probabilities. Revision `0b687a633a0735ba2cf56ee3adc7fe879c6ff5fe`; three snapshot file hashes are checked before load. |
| `dashboard` | Optional Streamlit interface on loopback with telemetry disabled. |

Select the feature names under `extractors` in a recipe. The acoustic
adapters load on demand. Put optional model files in the local cache
before use. The core package contains no model weights.
