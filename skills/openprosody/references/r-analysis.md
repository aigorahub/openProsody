# Analyze runs in R

The R package is native MIT code in the release repository. Install the
tag after release.

```r
remotes::install_github("aigorahub/openProsody", subdir = "r", ref = "v0.2.0")
```

To create the example data, install the pinned Python CLI
`openprosody==0.2.0` and replay the packaged demo.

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

Read timed turns with `read_openprosody_dialogue()` and Praat interval or
point tiers with `read_praat_textgrid()`. When you want to run the Python
renderer from R, pass an argument vector to `openprosody_run_cli()`,
which returns the exit status and output lines.

Build overlap-aware speaker holdouts with `openprosody_loso_folds()`,
then evaluate paired contrasts using `openprosody_voice_permutation()`
(exact swaps through 20 voices, seeded Monte Carlo above 20) and
`openprosody_voice_sign_test()` for voice-level wins and losses. Pass
shared out-of-fold predictions to `openprosody_confounding_audit()` when
comparing Python and R directly, and construct a mixed-model formula with
a speaker random intercept using `openprosody_lme4_formula()` to fit with
`lme4`.

`openprosody_sousa_context()` returns the Sousa et al. Table 2 reference
values. Install optional audio packages as needed (`rPraat` for Praat
files, `tuneR` for waveforms, `soundgen` for synthesis, and `wrassp` for
speech analysis), keeping each package's measurements separate until you
verify its units and time windows.
