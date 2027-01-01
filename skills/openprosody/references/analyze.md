# Analyze spoken words and acoustic cues

Install `openprosody==0.2.0` in a separate environment. The packaged demo
gives you a recording and an offline report. Preview transcription on one
of its WAVs without sending it to a provider.

```sh
openprosody demo
set -- runs/demo/audio/*.wav
openprosody analyze transcript "$1" --model gemini-4-helium --output transcript.json --dry-run
openprosody eval runs/demo/manifest.json --ungrouped
```

The command uses `gemini-4-carbon` unless you pass `--model`. That suits an
interview or a focus group, and a smaller model is enough for one short clip.

The token parser renders the same transcript in three views.

- `plain` keeps the spoken words.
- `heard_marks_only` also keeps audible marks such as pauses, pitch changes,
  laughter, and breath.
- `all_marks` keeps the original acoustic and judged marks.

For long recordings, the transcript stage runs across 600-second windows
with up to 300 seconds of speaker-identification context, rebasing
timestamps to sample offsets in the original WAV and marking unclear
overlaps with an unknown speaker label. The evidence stage accepts a
segment ID, a quote, and explicit start and end token offsets, checks the
quote against those offsets, pairs it with the annotated source, and
records rejected spans in `dropped_findings_count`. Run
`openprosody analyze evidence` on a transcript JSON for that stage, and
always preview and confirm paid analysis with the exact plan hash.

Core acoustic measurements compute intensity over active-speech frames,
providing pitch, intensity, and duration context for each delivery. Keep
clean heard-word verification separate from what a transcript hears after
degradation.

List a feature extractor in your recipe to load its optional dependency:

- `parselmouth` adds Praat-Parselmouth measurements under GPLv3.
- `opensmile` adds eGeMAPS under the audEERING Research License, where
  commercial use requires separate terms.
- `wav2vec2` loads the pinned local XLS-R snapshot
  `0b687a633a0735ba2cf56ee3adc7fe879c6ff5fe` after verifying all three
  file hashes, so place the snapshot in the local cache before running.
