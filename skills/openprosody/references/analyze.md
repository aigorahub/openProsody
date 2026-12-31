# Analyze spoken words and acoustic cues

Install `openprosody==0.1.0` in a separate environment. The packaged demo
gives you a recording and an offline report. Preview transcription on one
of its WAVs without sending it to a provider.

```sh
openprosody demo
set -- runs/demo/audio/*.wav
openprosody analyze transcript "$1" --output transcript.json --dry-run
openprosody eval runs/demo/manifest.json --ungrouped
```

The token parser renders the same transcript in three views.

- `plain` keeps the spoken words.
- `heard_marks_only` also keeps audible marks such as pauses, pitch changes,
  laughter, and breath.
- `all_marks` keeps the original acoustic and judged marks.

For long recordings, the transcript stage uses 600-second windows and a
speaker-identification anchor of up to 300 seconds. It rebases timestamps
to sample offsets in the original WAV. Overlapping speech can have an
unknown speaker. The evidence stage takes a segment ID, a quote, and explicit
start and end token offsets. It checks the quote against the words at those
offsets, pairs it with the annotated source, and reports dropped findings.
Run the `analyze` subcommand with mode `evidence` and a transcript JSON to
use that stage. Preview and confirm paid analysis with the exact plan hash.

Core acoustics use active-speech frames for intensity. Pitch, intensity,
and duration give context for the delivery. Keep clean word verification
separate from what a transcript heard in the degraded recording.

Select a feature in the recipe to load its optional dependency.

- `parselmouth` adds Praat-Parselmouth measurements. Its code uses GPLv3.
- `opensmile` adds eGeMAPS. Commercial use requires a separate license
  under the audEERING Research License.
- `wav2vec2` uses the pinned XLS-R snapshot
  `0b687a633a0735ba2cf56ee3adc7fe879c6ff5fe`. Put the snapshot in the local
  cache before use. The extractor checks the three file hashes and uses
  local files only.
