# Analyze prosody in R

Install the native MIT package from the release tag.

```r
remotes::install_github("aigorahub/openProsody", subdir = "r", ref = "v0.1.0")
library(openprosody)

clips <- read_openprosody_clips("runs/demo")
labels <- vapply(clips, function(clip) clip$expected, character(1))
scores <- vapply(clips, function(clip) clip$scores$direct_audio$p_high, numeric(1))
openprosody_auc(labels, scores)
```

Use `read_openprosody_run()` for study metadata, `read_openprosody_dialogue()`
for turns, and `read_praat_textgrid()` for interval and point tiers.
`openprosody_run_cli()` takes an argument vector and returns the status and
output from the installed Python CLI. Native R statistics need no Python
renderer.

Use `openprosody_loso_folds()` for overlap-aware holdouts,
`openprosody_voice_permutation()` for swaps within voices, and
`openprosody_voice_sign_test()` for voice wins and losses. The permutation
can average a list of contrasts per voice. It computes exact fractions
through 20 voices and uses seeded Monte Carlo above that count.
`openprosody_confounding_audit()` takes shared predictions, so results
can be compared directly with Python. Fit the formula from
`openprosody_lme4_formula()` with `lme4` when a mixed model is appropriate.

`openprosody_sousa_context()` returns the published human reference values.
Optional audio work can use `rPraat`, `tuneR`, `soundgen`, or `wrassp`.
Keep their feature units and time windows with the analysis.
