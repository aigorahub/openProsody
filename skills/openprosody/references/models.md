# Select a model or register a local adapter

Use Python 3.12 to 3.14 and `openprosody==0.1.0`. Check the built-in voices
and the number of planned calls before approving a provider run.

```sh
openprosody init minimal_pairs study.yaml
openprosody dry-run study.yaml --provider all
```

Gemini speech uses a Gemini API key. Decisions use the same provider
with a separate model and endpoint. ElevenLabs v4 uses a voice ID from
its library. Use a current Infinity voice such as Talia for the English
recipe, or another registered voice that matches the language of the
text. The Python adapter requests PCM at 24 kHz and frames it as WAV.
For existing recordings, use `provider: local` with a WAV directory.

To use an OpenAI-compatible server, define a profile in an operator-owned
JSON file and point `OPENPROSODY_PROFILES` to it. Give the profile an
endpoint including its version prefix, a revision, and declared capabilities.
Put the name of any credential environment variable in the profile. Keep
credential values outside recipes and profiles.

- `tts` uses `/v1/audio/speech`.
- `chat_text` and `chat_audio` use `/v1/chat/completions`. Declare audio
  only when the server accepts WAV audio input in the supported format.
- `decision_pmf` allows a registered scorer to return probabilities
  or label log probabilities for decisions.

Register a Python callable with `openprosody.plugins.register_callable`
or specify a command in the operator file with a fixed executable, its
argument vector, revision, capability, and optional timeout. Commands
take JSON on stdin and emit WAV or JSON on stdout. Bump the revision
when the implementation changes.

A recipe chooses a profile or plugin ID. It cannot install code, choose an
unregistered command or endpoint, or name a credential variable. Calls
refuse redirects. The resolved identity is bound into the plan and cache
key, so switching the endpoint or plugin requires a new preview.
