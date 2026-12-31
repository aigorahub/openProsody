# Simulate recording conditions and conversations

Use `minimal_pairs`, `negation_hedging`, or `involvement_ladder` for a
controlled delivery test. Use `cross_dialect` for transfer,
`noise_crosstalk` for degraded and overlapping clips, and `real_comments`
for existing recordings. Use `interview_simulation`,
`focus_group_simulation`, or `social_conversation` for a conversation
with timed turns.

Add named recording conditions to a clip recipe. Give each condition a
preset and optional intensity.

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

The renderer follows the physical signal path.

1. Resample to 24 kHz and propagate each speaker through distance, delay,
   and the room response.
2. Add room noise, talker babble, HVAC rumble, and impulses against a
   shared speech reference. Babble and colored noise use speech-band SNR
   from 300 to 3400 Hz. HVAC uses broadband RMS. Impulses use peak level.
3. Filter through the microphone response. Add self-noise and 50 or 60 Hz
   hum. Apply fixed preamp gain or automatic gain control.
4. Apply soft or hard saturation. Phone conditions can then band-limit,
   resample to 8 kHz, quantize, and add dither.
5. Apply packet dropouts without shortening the recording. Record final
   dBFS and the clipped fraction from the exported PCM.

Paired conditions use the same dry take. A render key binds the seed,
configuration, revision, and every source, overlap, reference, and noise
asset. The scorer cache uses the bytes sent to the scorer.

A scene sets participants and the pause or overlap before each turn.
Render it with `dialogue` using the confirmed preview hash. Use one WAV
per turn for local participants. Review `turns.csv` and
`diarization.rttm` against `dialogue.wav`. The manifest uses sample offsets
and records all speakers overlapping a turn.
