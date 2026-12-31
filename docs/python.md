# Analyze prosody in Python

Every run writes a manifest that records clips, labels, transforms, and
scores. The built-in demo gives you a small local fixture for inspecting
that structure.

```python
import json
from pathlib import Path
from openprosody.eval import evaluate

manifest = json.loads(Path("runs/demo/manifest.json").read_text())
result = evaluate(manifest)
print(result["scorer_auc"])
print(result["paired_scores"])
```

Run `openprosody eval` to write JSON results (adding `--ungrouped` to
inspect the speaker leakage diagnostic), or run `openprosody report` to
generate HTML alongside refreshed JSON. By default, acoustic classifiers
run with speaker-held-out folds and exclude overlapping speakers from
training. Because the demo has only a handful of clips, treat its numbers
as a format check rather than a study-level estimate.

The core package computes signal and active-speech measurements using
NumPy and SciPy. Install an optional extra when you need additional
extractors or the local dashboard:

| Extra | Measurements and terms |
| --- | --- |
| `parselmouth` | Praat pitch and intensity through Praat-Parselmouth, GPLv3. |
| `opensmile` | eGeMAPS, under the audEERING Research License. Commercial use requires separate terms. |
| `wav2vec2` | Local XLS-R emotion probabilities. Revision `0b687a633a0735ba2cf56ee3adc7fe879c6ff5fe`; three snapshot file hashes are checked before load. |
| `dashboard` | Optional Streamlit interface on loopback with telemetry disabled. |

List the feature names you want under `extractors` in your recipe so each
optional adapter loads on demand. Place optional model files in the local
cache beforehand, because the core package ships no model weights.
