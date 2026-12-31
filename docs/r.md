# Analyze prosody in R

Install the native MIT-licensed R package from the release tag.

```r
remotes::install_github("aigorahub/openProsody", subdir = "r", ref = "v0.1.0")
library(openprosody)

clips <- read_openprosody_clips("runs/demo")
labels <- vapply(clips, function(clip) clip$expected, character(1))
scores <- vapply(clips, function(clip) clip$scores$direct_audio$p_high, numeric(1))
openprosody_auc(labels, scores)
```

For reading study outputs, `read_openprosody_run()` loads run metadata,
`read_openprosody_dialogue()` loads timed turns, and
`read_praat_textgrid()` parses Praat interval and point tiers. When you
also want to trigger audio rendering from R, `openprosody_run_cli()`
passes an argument vector to the installed Python CLI and returns its
exit status and output. Statistical analysis in R requires no Python
dependency.

The package provides `openprosody_loso_folds()` for overlap-aware
speaker holdouts, `openprosody_voice_permutation()` for paired swaps
within voices, and `openprosody_voice_sign_test()` for voice-level wins
and losses. The permutation test averages a list of contrasts per voice,
computing exact fractions through 20 voices and seeded Monte Carlo draws
above 20. `openprosody_confounding_audit()` accepts shared out-of-fold
predictions for direct Python-R comparison, and
`openprosody_lme4_formula()` builds a mixed-model formula ready for
`lme4`.

`openprosody_sousa_context()` returns the published human reference
values. If you add acoustic tools such as `rPraat`, `tuneR`, `soundgen`,
or `wrassp`, keep their feature units and time windows recorded alongside
your analysis.
