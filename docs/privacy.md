# Data flow and GDPR

The packaged demo replays synthetic audio and recorded scores locally. In
the static web lab, live requests go directly from your browser to the
selected provider while API keys stay in memory until you reload or
select Clear keys. The optional local dashboard binds only to loopback
and turns Streamlit telemetry off.

Local WAV runs skip remote scoring by default unless you pass
`--score-local`, and dry runs for transcription or decision tagging report
the planned request count, maximum paid calls, arms, and plan hash before
anything runs. Passing `--offline` restricts a run to cached responses and
local computation, though cache files and run outputs can still hold
transcripts, scores, and audio after an offline run.

Comment tables are checked against a field allowlist on CSV headers and
JSON keys, yet free text and voice recordings can still identify a
person. Keep controlled inputs, caches, and outputs inside the storage
and sharing boundaries of your study.

A voice recording can contain personal data whenever it relates to an
identifiable individual. Under GDPR Articles 4 and 9, the special
category for biometric data applies to specific technical processing for
unique identification, so review which rules govern your data and
research purpose before collecting or sharing human speech.
[GDPR, Articles 4 and 9](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng/)
