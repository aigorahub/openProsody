# Choose and configure models

Each recipe selects a voice provider and model, reading service
credentials from environment variables. Gemini reads `GEMINI_API_KEY` or
`GOOGLE_API_KEY`, while ElevenLabs reads `ELEVENLABS_API_KEY` with
current voice library IDs and requests 24 kHz PCM that openProsody frames
as WAV.

## Choose a model that fits the job

Most scoring looks at one short answer at a time, and a small model does
that well. We keep the larger ones for long recordings. The recipe
default is new in version 0.2.0. Recipes in version 0.1.0 use
`gemini-4-carbon` and the earlier question described under the table.

| Job | Default | Why |
| --- | --- | --- |
| Score or transcribe one answer in a recipe | `gemini-4-helium` | It did about as well as larger models, or better, on our synthetic clips |
| Tag turns with your own questions | `gemini-decision-2` | It returns a probability for every option and barely changes between runs |
| Write a marked transcript with `openprosody analyze transcript` | `gemini-4-carbon` | We chose the larger model for long audio with several speakers, and haven't compared it with smaller ones there |

The wording of the question matters as much as the model. The
`direct_audio` scorer asks only about tone of voice, so its score can
disagree with the transcript score for the same clip. On 60 synthetic
clips that were not used to choose the wording, this question separated
pleased from reluctant takes with an AUC of 0.93 on `gemini-4-helium`. The
earlier question, which asked whether the speaker liked the sample, reached
0.77, and `gemini-4-carbon` reached 0.64 with the new one. With the earlier
question the two models tied at 0.74 across all 120 clips. These are small
tests on generated voices, so check any scorer on your own recordings.

Two limits showed up in the same tests. `gemini-decision-2` was close to
guessing when asked whether a speaker was being sarcastic (AUC 0.61 on 50
clips), where `gemini-4-helium` reached 0.98. We also have little evidence
outside English. `gemini-4-helium` scored lower in Korean (0.82) than in
Japanese or Mandarin, and only 3 of the 13 Korean clips were pleased takes.

To use another model, change `model` under `scorers` in your recipe. A
recipe you created with version 0.1.0 still names `gemini-4-carbon`, so
change it to `gemini-4-helium` when you upgrade. The command
`openprosody analyze transcript` uses `gemini-4-carbon` for a recording of
any length, and you can add `--model gemini-4-helium` for a short clip.

Scores from different models or questions aren't comparable, and replaying
a saved run offline needs the same version of openProsody that made it.

## Use your own recordings and servers

For existing recordings, set the voice provider to `local`, the model to
`wav`, and `local_audio` to your WAV directory. Clip filenames follow
`text-id~voice-id~delivery-id.wav` (percent-encoding path characters in
IDs), while scenes match WAV files by turn ID. Remote scoring skips local
clips unless you pass `--score-local`.

To connect a local OpenAI-compatible server, register it in an
operator-owned JSON file:

```json
{
  "profiles": {
    "local-model": {
      "base_url": "http://127.0.0.1:8000/v1",
      "revision": "1",
      "capabilities": ["tts", "chat_text", "chat_audio", "decision_pmf"]
    }
  }
}
```

Point `OPENPROSODY_PROFILES` to that JSON file, then set
`provider: openai_compat` and `profile_id: local-model` in the recipe (or
pass `--profile local-model --model MODEL_ID` for standalone decisions).
Speech requests call `/audio/speech` and scoring calls
`/chat/completions`. Declare only the capabilities your server actually
supports, and note that any credential-bearing endpoint outside loopback
requires HTTPS.

You can also register an in-process Python callable or a fixed command
under the operator's `plugins` mapping, where commands read JSON on stdin
and write WAV or JSON bytes on stdout using declared `argv`, `revision`,
`capabilities`, and an optional `timeout` in seconds. Recipes can select
an existing `plugin_id`, but only the operator can authorize an
executable, endpoint, or credential variable. Changing a resolved adapter
identity invalidates older plans and cache entries.
