# Data flow and GDPR

The packaged demo replays synthetic audio and recorded scores locally.
The static web lab sends live requests directly to the selected
provider. It keeps keys in memory and provides Clear keys. The local
dashboard binds to loopback and disables Streamlit telemetry.

Local WAV runs skip remote scoring by default. The `--score-local`
option includes remote scorers selected in the recipe. Live transcription
and decision plans show which calls they will send. Use `--offline` to
restrict a run to cached responses and local processing. The cache and
run outputs can contain transcripts, scores, and audio even when the
command is offline.

Comment inputs use a field allowlist. It checks the header and JSON keys.
Prose and audio can still identify an individual. Keep controlled inputs,
cache files, and outputs within the storage and sharing rules of your study.

A recording can contain personal data when it relates to a person who
is identifiable. Under GDPR Articles 4 and 9, the special category for
biometric data concerns processing for unique identification. Review
which rules apply to the data and purpose of the study.
[GDPR, Articles 4 and 9](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng/)
