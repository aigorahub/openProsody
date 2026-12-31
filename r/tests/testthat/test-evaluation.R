test_that("AUC and grouped folds preserve ties and purge overlapping speakers", {
  expect_equal(openprosody_auc(c("low", "high", "low", "high"), c(0, 0.5, 0.5, 1)), 0.875)
  clips <- list(
    list(target_speaker = "a", speaker_ids = c("a", "b")),
    list(target_speaker = "b", speaker_ids = c("b", "c")),
    list(target_speaker = "c", speaker_ids = "c")
  )
  first <- openprosody_loso_folds(clips)[[1L]]
  expect_equal(first$test, 1L)
  expect_equal(first$train, 3L)
})

test_that("exact, tied and sampled voice permutations retain their contracts", {
  test <- openprosody_voice_permutation(c("0.1", "0.2", "0.3", "0.4"))
  expect_equal(test$p_two_sided, 0.125)
  expect_equal(test$no_ties_lower_bound, 0.125)
  expect_equal(openprosody_voice_permutation(c("1", "1", "1", "4.16e-17"))$p_two_sided, 0.25)
  null <- openprosody_voice_sign_test(c(4.16e-17, 0, 0, 0))
  expect_equal(null$wins, 0)
  expect_equal(null$p_two_sided, 1)
  expect_equal(openprosody_voice_permutation(c(1, 1))$status, "not enough voices")
  sampled <- openprosody_voice_permutation(rep(1, 21), seed = 7)
  expect_equal(sampled$draws, 100000)
  expect_true(sampled$p_two_sided >= 1 / 100001)
  expect_true(sampled$p_two_sided < 0.001)
  expect_identical(sampled, openprosody_voice_permutation(rep(1, 21), seed = 7))
})

test_that("voice averages and round trip decimals retain exact swap totals", {
  nested <- list(c(1, 0, 0), c(1, 1, 0), rep(-1, 3), rep(-0.4, 3))
  expect_identical(openprosody_voice_permutation(nested)$p_two_sided, 0.875)
  round_trip <- c(0.1 + 0.2, -0.1, -0.2, 0.45)
  expect_identical(openprosody_voice_permutation(round_trip)$p_two_sided, 0.5)
})

test_that("the confounding audit ignores controls before reading their labels", {
  expect_identical(openprosody_confounding_audit(list(list(control = TRUE, expected = "neutral"))), list())
})
