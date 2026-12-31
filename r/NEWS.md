# openprosody 0.1.0

* Initial CRAN submission.
* Added manifest and dialogue readers (`read_openprosody_run()`,
  `read_openprosody_clips()`, `read_openprosody_dialogue()`) and a native
  'Praat' 'TextGrid' parser (`read_praat_textgrid()`) supporting long and
  short interval and point tiers in UTF-8 and UTF-16.
* Added speaker-grouped evaluation utilities (`openprosody_auc()`,
  `openprosody_loso_folds()`, `openprosody_voice_permutation()`,
  `openprosody_voice_sign_test()`, and `openprosody_confounding_audit()`)
  with overlap-aware speaker exclusion and exact rational within-voice sign
  permutations through 20 voices.
* Added published human acoustic reference values
  (`openprosody_sousa_context()`), an 'lme4' random-intercept formula helper
  (`openprosody_lme4_formula()`), and an optional 'Python' command line
  wrapper (`openprosody_run_cli()`).
