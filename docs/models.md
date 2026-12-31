# Configure open and local models

A recipe selects a voice provider and model. Gemini uses
`GEMINI_API_KEY` or `GOOGLE_API_KEY`. ElevenLabs uses
`ELEVENLABS_API_KEY` and current voice library IDs. The ElevenLabs
adapter requests 24 kHz PCM and returns WAV bytes to the study.
Both service credentials come from the process environment.

For local recordings, set the voice provider to `local`, its model to
`wav`, and the recipe's `local_audio` to a WAV folder. Clip names use
`text-id~voice-id~delivery-id.wav` and percent-encode path characters in IDs.
A scene uses turn IDs. The CLI skips remote scoring for local clips unless
you pass `--score-local`.

This operator-owned JSON file registers a local OpenAI-compatible service.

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

Point `OPENPROSODY_PROFILES` to that file. Select
`provider: openai_compat` and `profile_id: local-model` in the recipe.
Standalone decisions use `--profile local-model --model MODEL_ID`.
The speech adapter uses `/audio/speech`. The scoring adapter uses
`/chat/completions`. Advertise only capabilities the endpoint supports.
A credential-bearing endpoint outside loopback requires HTTPS.

As an alternative, register an in-process Python callable or a fixed
command in the operator's `plugins` mapping. Commands receive JSON on
stdin and return WAV or JSON bytes on stdout. Specify `argv`,
`revision`, `capabilities`, and an optional `timeout` in seconds.
A recipe can refer to an existing `plugin_id`. Only the operator can
authorize an executable, endpoint, or credential variable. Changing the
resolved adapter identity invalidates old plans and cache entries.
