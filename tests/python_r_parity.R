args <- commandArgs(trailingOnly = TRUE)
fixture <- jsonlite::fromJSON(args[1L], simplifyVector = FALSE)
library(openprosody)

folds <- lapply(openprosody_loso_folds(fixture$clips), function(fold) {
  list(train = as.list(fold$train - 1L), test = as.list(fold$test - 1L))
})
predictions <- vapply(fixture$predictions, function(value) if (is.null(value)) NA_real_ else value,
                      numeric(1))
labels <- vapply(fixture$clips, function(row) row$expected, character(1))
paired <- lapply(fixture$contrasts, function(values) {
  differences <- lapply(values, unlist, use.names = FALSE)
  p <- openprosody_voice_permutation(differences)
  s <- openprosody_voice_sign_test(differences)
  list(p = p$p_two_sided, draws = p$draws, lower = p$no_ties_lower_bound, sign = s)
})
mc <- openprosody_voice_permutation(rep(1, 21), seed = 17L)
output <- list(
  folds = folds, auc = openprosody_auc(labels, predictions), exact = paired,
  confounding = openprosody_confounding_audit(fixture$clips, predictions),
  sousa = openprosody_sousa_context(),
  mc = list(draws = mc$draws, p = mc$p_two_sided)
)
jsonlite::write_json(output, args[2L], auto_unbox = TRUE, digits = 17L, na = "null")
