test_that("manifest readers retain speaker and sample boundaries", {
  root <- tempfile()
  dir.create(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  jsonlite::write_json(list(schema_version = 1L, clips = list(list(
    id = "one", target_speaker = "a", speaker_ids = c("a", "b")
  ))), file.path(root, "manifest.json"), auto_unbox = TRUE)
  jsonlite::write_json(list(schema_version = 1L, turns = list(list(
    turn_id = "first", speaker_id = "a", start_sample = 12L, end_sample = 24L
  ))), file.path(root, "dialogue_manifest.json"), auto_unbox = TRUE)
  expect_identical(read_openprosody_run(root)$clips[[1L]]$id, "one")
  expect_equal(unlist(read_openprosody_clips(root)[[1L]]$speaker_ids), c("a", "b"))
  expect_equal(read_openprosody_dialogue(root)$turns[[1L]]$end_sample, 24L)
})

test_that("TextGrid long and short tiers preserve interval times and escaped quotes", {
  path <- tempfile(fileext = ".TextGrid")
  on.exit(unlink(path), add = TRUE)
  writeLines(c(
    'File type = "ooTextFile"', 'Object class = "TextGrid"', '',
    'xmin = 0', 'xmax = 2', 'tiers? <exists>', 'size = 1', 'item []:',
    '  item [1]:', '    class = "IntervalTier"', '    name = "speaker"',
    '    xmin = 0', '    xmax = 2', '    intervals: size = 1',
    '    intervals [1]:', '        xmin = 0.25', '        xmax = 1.5',
    '        text = "They said ""yes""."'
  ), path)
  long <- read_praat_textgrid(path)
  writeLines(c(
    'File type = "ooTextFile short"', '"TextGrid"', '0', '2', '<exists>', '1',
    '"IntervalTier"', '"speaker"', '0', '2', '1', '0.25', '1.5', '"They said ""yes""."'
  ), path)
  expect_equal(read_praat_textgrid(path), long)
  expect_identical(long$text, 'They said "yes".')
  expect_equal(long$start, 0.25)
})

test_that("CLI wrapper returns the process status and preserves argument boundaries", {
  executable <- file.path(R.home("bin"), "Rscript")
  result <- openprosody_run_cli(c("-e", 'cat(commandArgs(TRUE)[1]); quit(status = 7)', "two words"),
                               executable = executable)
  expect_equal(result$status, 7)
  expect_identical(result$output, "two words")
})

test_that("reference values and mixed effects formula are available", {
  expect_equal(openprosody_sousa_context()$features$pitch_sd_hz[[2]][[1]], 59.49)
  form <- openprosody_lme4_formula("liking", c("condition", "level"), "voice")
  expect_equal(all.vars(form), c("liking", "condition", "level", "voice"))
})

test_that("lme4 parses the mixed effects formula when installed", {
  skip_if_not_installed("lme4")
  form <- openprosody_lme4_formula("liking", c("condition", "level"), "voice")
  values <- data.frame(
    liking = seq_len(12), condition = rep(c("clean", "room"), 6),
    level = rep(c("low", "low", "high"), 4), voice = rep(c("a", "b", "c"), each = 4)
  )
  parsed <- lme4::lFormula(form, values)
  expect_identical(names(parsed$reTrms$cnms), "voice")
})
