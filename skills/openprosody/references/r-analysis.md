# Analyze runs in R

The R package is native MIT code in the release repository. Install the
tag after release.

```r
remotes::install_github("aigorahub/openProsody", subdir = "r", ref = "v0.1.0")
```

To create the example data, install the pinned Python CLI
`openprosody==0.1.0` and replay the packaged demo.

```sh
openprosody demo
```

```r
library(openprosody)
run <- read_openprosody_run("runs/demo")
clips <- read_openprosody_clips("runs/demo")
labels <- vapply(clips, function(clip) clip$expected, character(1))
scores <- vapply(clips, function(clip) clip$scores$direct_audio$p_high, numeric(1))
openprosody_auc(labels, scores)
```

Use `read_openprosody_dialogue()` for turns and `read_praat_textgrid()` for
interval and point tiers. Use `openprosody_run_cli()` with an argument
vector to call the installed Python renderer. It returns the exit status
and output lines.

Use `openprosody_loso_folds()` to remove related speakers from each training
fold. Run `openprosody_voice_permutation()` on voice-level pairs or a list of
within-voice contrasts. It uses exact swaps through 20 voices and seeded
Monte Carlo for larger groups. The sign test uses voice wins and losses.
Use the confounding audit with shared out-of-fold predictions when comparing
with Python. `openprosody_lme4_formula()` constructs a mixed-model formula
with a speaker random intercept. Fit it separately with `lme4`.

`openprosody_sousa_context()` returns Sousa et al. Table 2 reference values.
Use `rPraat` for other Praat workflows, `tuneR` for waveform work, `soundgen`
for acoustic synthesis, and `wrassp` for speech analysis. Install these
optional packages when you need them. Keep package-specific measurements
separate until you verify their units and windows.
