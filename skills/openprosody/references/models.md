# Select a model or register a local adapter

Use Python 3.12 to 3.14 and `openprosody==0.1.0`. Check the built-in voices
and the number of planned calls before approving a provider run.

```sh
openprosody init minimal_pairs study.yaml
openprosody dry-run study.yaml --provider all
```

Gemini speech synthesis and Gemini Decisions share the same Gemini API
key across separate models and endpoints. ElevenLabs v4 requires a voice
ID from its library, such as the current Infinity voice Talia for English
or another registered voice matching the language of the text, and the
Python adapter requests 24 kHz PCM and frames it as WAV. For existing
recordings, set `provider: local` with a WAV directory.

To connect an OpenAI-compatible server, add a profile to an operator-owned
JSON file and point `OPENPROSODY_PROFILES` to it, specifying the base URL
with its version prefix, a revision, declared capabilities, and the name
of any credential environment variable (never the secret value itself).

- `tts` calls `/v1/audio/speech`.
- `chat_text` and `chat_audio` call `/v1/chat/completions`; declare
  `chat_audio` only when the server accepts WAV audio input in the
  supported format.
- `decision_pmf` lets a registered scorer return probabilities or label
  log probabilities for decisions.

You can also register a Python callable through
`openprosody.plugins.register_callable` or define a fixed executable in
the operator file with its `argv`, `revision`, `capabilities`, and an
optional `timeout`. Command plugins read JSON on stdin and write WAV or
JSON on stdout; bump the revision whenever the implementation changes.

Recipes may only select an existing profile or plugin ID: they cannot
install code, invoke an unregistered command or endpoint, or name a
credential variable, and HTTP calls refuse redirects. Because the
resolved adapter identity is part of the plan and cache key, switching an
endpoint or plugin requires a new preview.
