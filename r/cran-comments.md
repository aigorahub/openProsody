## R CMD check results

0 errors | 0 warnings | 1 note

* This is a new release.

## Notes on optional tools and dependencies

* All statistical functions, manifest readers, 'Praat' 'TextGrid' parsing,
  runnable examples, and CRAN tests run in pure R without 'Python' or an
  installed `openprosody` executable.
* `openprosody_run_cli()` is an optional wrapper around the companion 'Python'
  command line tool. Its example is guarded by
  `if (nzchar(Sys.which("openprosody")))` and its unit test exercises the
  argument-forwarding contract using `Rscript`.
* `lme4` is listed in `Suggests`; the formula helper `openprosody_lme4_formula()`
  constructs a base R `formula` object without loading `lme4`, and the optional
  `lme4::lFormula()` parsing test is guarded by `skip_if_not_installed("lme4")`.
* When `openprosody_voice_permutation()` uses seeded Monte Carlo sampling for
  more than 20 voices, it restores `.Random.seed` on exit so the caller's
  random stream is left unchanged.

## Test environments

* Local macOS (arm64), R 4.6.1 (`R CMD check --as-cran --no-manual`, including
  `_R_CHECK_DEPENDS_ONLY_=true`)
* GitHub Actions (`ubuntu-latest`, `macos-latest`, `windows-latest`), R release
  (`R CMD check --as-cran --no-manual` and `_R_CHECK_DEPENDS_ONLY_=true`)
