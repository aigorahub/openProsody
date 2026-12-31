# Configure open and local models

Each recipe selects a voice provider and model, reading service
credentials from environment variables. Gemini reads `GEMINI_API_KEY` or
`GOOGLE_API_KEY`, while ElevenLabs reads `ELEVENLABS_API_KEY` with
current voice library IDs and requests 24 kHz PCM that openProsody frames
as WAV.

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
