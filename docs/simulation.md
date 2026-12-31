# Simulate recording conditions and conversations

Choose `minimal_pairs`, `negation_hedging`, or `involvement_ladder` to
test vocal delivery on controlled wording. To examine dialect transfer,
acoustic degradation, or existing recordings, start with `cross_dialect`,
`noise_crosstalk`, or `real_comments`. For multi-speaker conversations
with timed turns, use `interview_simulation`, `focus_group_simulation`,
or `social_conversation`.

You can attach named recording conditions to any clip recipe by specifying
a preset and an optional intensity level.

```yaml
recording:
  - studio
  - preset: laptop_kitchen
    intensity: light
  - preset: phone_call
    intensity: heavy
  - preset: focus_group_table
    intensity: medium
```

The audio renderer follows the physical signal path in order.

1. Resample each voice to 24 kHz and propagate it through distance,
   delay, and the room response.
2. Mix room noise, talker babble, HVAC rumble, and short impulses against
   a shared speech reference. Babble and colored noise use speech-band SNR
   from 300 to 3400 Hz, HVAC uses broadband RMS, and impulses use peak
   level.
3. Apply microphone EQ, add self-noise and 50 or 60 Hz hum, and run fixed
   preamp gain or automatic gain control.
4. Apply soft or hard saturation. Telephone conditions can then
   band-limit, resample to 8 kHz, quantize, and add dither.
5. Insert packet dropouts without shortening the clip, then record final
   dBFS and the clipped fraction from the exported PCM.

Paired recording conditions always render from the same dry take so
degradation does not change the underlying performance. A render key binds
the seed, configuration, revision, and every source, overlap, reference,
and noise file, while the scorer cache hashes the exact bytes sent to the
scorer.

A scene recipe defines participants along with the pause or overlap before
each turn. Render it with the `dialogue` command using the confirmed
preview hash, supplying one WAV per turn for local speakers. Inspect
`turns.csv` and `diarization.rttm` alongside `dialogue.wav`; the manifest
stores turn boundaries in sample offsets and lists every speaker who
overlaps a turn.
