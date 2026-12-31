.binary_labels <- function(labels) {
  if (is.list(labels)) labels <- unlist(labels, use.names = FALSE)
  if (is.character(labels)) {
    if (!all(is.na(labels) | labels %in% c("low", "high"))) {
      stop("Labels must be low or high.", call. = FALSE)
    }
    return(as.integer(labels == "high"))
  }
  if ((!is.numeric(labels) && !is.logical(labels)) ||
      !all(is.na(labels) | labels %in% c(0, 1))) {
    stop("Labels must be binary.", call. = FALSE)
  }
  as.integer(labels)
}

openprosody_auc <- function(labels, scores) {
  y <- .binary_labels(labels)
  if (!is.numeric(scores) || length(scores) != length(y)) {
    stop("One numeric score is required per label.", call. = FALSE)
  }
  valid <- !is.na(y) & is.finite(scores)
  y <- y[valid]
  positives <- sum(y == 1L)
  negatives <- sum(y == 0L)
  if (!positives || !negatives) return(NA_real_)
  ranks <- rank(scores[valid], ties.method = "average")
  (sum(ranks[y == 1L]) - positives * (positives + 1) / 2) / (positives * negatives)
}

openprosody_loso_folds <- function(clips) {
  if (is.data.frame(clips)) {
    targets <- as.character(clips$target_speaker)
    members <- as.list(clips$speaker_ids)
  } else {
    targets <- vapply(clips, function(row) row$target_speaker, character(1))
    members <- lapply(clips, function(row) unlist(row$speaker_ids, use.names = FALSE))
  }
  if (!length(targets)) return(list())
  if (length(members) != length(targets) || anyNA(targets) ||
      any(!mapply(function(target, speakers) target %in% speakers, targets, members))) {
    stop("Every target speaker must appear among its clip speakers.", call. = FALSE)
  }
  result <- lapply(sort(unique(targets), method = "radix"), function(speaker) {
    test <- which(targets == speaker)
    excluded <- unique(unlist(members[test], use.names = FALSE))
    train <- which(vapply(members, function(item) !any(item %in% excluded), logical(1)))
    list(speaker = speaker, train = train, test = test)
  })
  unname(result)
}

.short_decimal <- function(value) {
  # Keep only the significant digits that round trip to the input double.
  for (precision in seq_len(17L)) {
    decimal <- trimws(formatC(value, digits = precision, format = "g", decimal.mark = "."))
    if (as.numeric(decimal) == value) return(decimal)
  }
  stop("Could not convert a finite contrast to decimal.", call. = FALSE)
}

.contrasts <- function(differences) {
  groups <- if (is.list(differences)) differences else as.list(differences)
  decimal <- lapply(groups, function(group) {
    if (!length(group) ||
        (!is.numeric(group) && (!is.character(group) ||
         anyNA(group) || !all(grepl("^[+-]?([0-9]+(\\.[0-9]*)?|\\.[0-9]+)([eE][+-]?[0-9]+)?$", group))))) {
      stop("Supply finite numeric contrasts or decimal strings.", call. = FALSE)
    }
    if (!all(is.finite(as.numeric(group)))) {
      stop("Voice contrasts must be finite.", call. = FALSE)
    }
    if (is.character(group)) group else vapply(group, .short_decimal, character(1))
  })
  means <- vapply(decimal, function(group) mean(as.numeric(group)), numeric(1))
  cells <- .decimal_weights(c(unlist(decimal, use.names = FALSE), "0.000000000001"))
  sizes <- lengths(decimal)
  ends <- cumsum(sizes)
  totals <- lapply(seq_along(sizes), function(i) {
    colSums(cells[(ends[i] - sizes[i] + 1):ends[i], , drop = FALSE])
  })
  tolerance <- cells[nrow(cells), ]
  for (i in seq_along(sizes)) {
    total <- matrix(totals[[i]], nrow = 1L)
    bounds <- .carry_digits(matrix(-sizes[i] * tolerance, nrow = 1L))[1L, ]
    if (.lex_ge(.carry_digits(total), bounds) && .lex_ge(.carry_digits(-total), bounds)) {
      means[i] <- 0
    }
  }
  list(numeric = means, totals = totals, sizes = sizes)
}

openprosody_voice_sign_test <- function(differences) {
  values <- .contrasts(differences)$numeric
  wins <- sum(values > 0)
  losses <- sum(values < 0)
  list(
    wins = wins, losses = losses, ties = length(values) - wins - losses,
    p_two_sided = if (wins + losses) stats::binom.test(wins, wins + losses)$p.value else 1
  )
}

.decimal_weights <- function(decimal) {
  parts <- strsplit(tolower(sub("^[+-]", "", decimal)), "e", fixed = TRUE)
  mantissa <- vapply(parts, function(part) part[[1]], character(1))
  exponent <- vapply(parts, function(part) if (length(part) > 1L) as.integer(part[[2]]) else 0L, integer(1))
  fractional <- ifelse(grepl(".", mantissa, fixed = TRUE), nchar(sub("^[^.]*\\.", "", mantissa)), 0L)
  shift <- exponent - fractional
  shift <- shift - min(0L, shift)
  digits <- paste0(gsub(".", "", mantissa, fixed = TRUE), strrep("0", shift))
  width <- ceiling(max(nchar(digits)) / 6) * 6
  digits <- paste0(strrep("0", width - nchar(digits)), digits)
  columns <- seq(1L, width, by = 6L)
  cells <- vapply(columns, function(start) as.numeric(substr(digits, start, start + 5L)),
                  numeric(length(decimal)))
  matrix(cells, nrow = length(decimal)) * ifelse(startsWith(decimal, "-"), -1, 1)
}

.carry_digits <- function(values) {
  columns <- ncol(values)
  if (columns > 1L) {
    for (column in seq.int(columns, 2L)) {
      carry <- floor(values[, column] / 1000000)
      values[, column] <- values[, column] - 1000000 * carry
      values[, column - 1L] <- values[, column - 1L] + carry
    }
  }
  values
}

.factor_length <- function(size) {
  factors <- numeric()
  divisor <- 2
  while (divisor * divisor <= size) {
    if (size %% divisor == 0) {
      factors <- c(factors, divisor)
      size <- size / divisor
    } else {
      divisor <- divisor + 1
    }
  }
  if (size > 1) factors <- c(factors, size)
  table(factors)
}

.scale_digits <- function(digits, factors) {
  base <- 1000000
  # Scale one count factor at a time to keep each digit within exact double arithmetic.
  for (factor in factors) {
    carry <- 0
    for (i in rev(seq_along(digits))) {
      value <- digits[i] * factor + carry
      carry <- floor(value / base)
      digits[i] <- value - carry * base
    }
    while (carry > 0) {
      next_carry <- floor(carry / base)
      digits <- c(carry - next_carry * base, digits)
      carry <- next_carry
    }
  }
  digits
}

.voice_weights <- function(contrasts) {
  factors <- lapply(contrasts$sizes, .factor_length)
  primes <- sort(unique(as.numeric(unlist(lapply(factors, names)))), method = "radix")
  multiplicities <- matrix(vapply(factors, function(factors) {
    counts <- as.integer(factors[as.character(primes)])
    counts[is.na(counts)] <- 0L
    counts
  }, integer(length(primes))), nrow = length(primes), ncol = length(factors))
  lcm_counts <- if (length(primes)) apply(multiplicities, 1L, max) else integer()
  weights <- lapply(seq_along(factors), function(i) {
    if (contrasts$numeric[i] == 0) return(0)
    total <- contrasts$totals[[i]]
    sign <- if (.carry_digits(matrix(total, nrow = 1L))[1L, 1L] < 0) -1 else 1
    magnitude <- .carry_digits(matrix(sign * total, nrow = 1L))[1L, ]
    # Split the leading carry into base-1e6 digits before multiplying.
    magnitude <- .carry_digits(matrix(c(0, magnitude), nrow = 1L))[1L, ]
    multiplier <- rep(primes, lcm_counts - multiplicities[, i])
    sign * .scale_digits(magnitude, multiplier)
  })
  width <- max(lengths(weights))
  do.call(rbind, lapply(weights, function(digits) c(rep(0, width - length(digits)), digits)))
}

.lex_ge <- function(values, threshold) {
  same <- rep(TRUE, nrow(values))
  greater <- rep(FALSE, nrow(values))
  for (column in seq_len(ncol(values))) {
    greater <- greater | (same & values[, column] > threshold[column])
    same <- same & values[, column] == threshold[column]
  }
  greater | same
}

openprosody_voice_permutation <- function(differences, seed = 0L) {
  contrasts <- .contrasts(differences)
  values <- contrasts$numeric
  n <- length(values)
  if (n < 4L) return(list(status = "not enough voices", voices = n))
  if (n <= 20L) {
    weights <- .voice_weights(contrasts)
    observed <- colSums(weights)
    positive <- .carry_digits(matrix(observed, nrow = 1L))
    negative <- .carry_digits(matrix(-observed, nrow = 1L))
    threshold <- if (.lex_ge(positive, negative[1, ])) positive[1, ] else negative[1, ]
    draws <- 2^n
    extreme <- 0
    for (start in seq(0, draws - 1, by = 4096L)) {
      ids <- seq.int(start, min(start + 4095, draws - 1))
      signs <- vapply(0:(n - 1L), function(bit) {
        1 - 2 * bitwAnd(bitwShiftR(as.integer(ids), bit), 1L)
      }, numeric(length(ids)))
      sums <- signs %*% weights
      extreme <- extreme + sum(.lex_ge(.carry_digits(sums), threshold) |
                               .lex_ge(.carry_digits(-sums), threshold))
    }
    return(list(method = "exact two-sided within-voice swaps", voices = n, draws = draws,
                p_two_sided = extreme / draws, no_ties_lower_bound = 2 / draws))
  }
  if (length(seed) != 1L || !is.numeric(seed) || !is.finite(seed)) {
    stop("Supply one finite Monte Carlo seed.", call. = FALSE)
  }
  previous <- if (exists(".Random.seed", envir = .GlobalEnv, inherits = FALSE)) .GlobalEnv$.Random.seed else NULL
  on.exit({
    if (is.null(previous)) {
      if (exists(".Random.seed", envir = .GlobalEnv, inherits = FALSE)) {
        rm(".Random.seed", envir = .GlobalEnv)
      }
    } else {
      assign(".Random.seed", previous, envir = .GlobalEnv)
    }
  }, add = TRUE)
  set.seed(as.integer(seed %% 2147483647))
  draws <- 100000L
  threshold <- abs(sum(values)) - 1e-12 * sum(abs(values))
  extreme <- 0L
  for (batch in seq_len(draws / 1000L)) {
    signs <- matrix(2L * sample.int(2L, 1000L * n, replace = TRUE) - 3L, ncol = n)
    extreme <- extreme + sum(abs(signs %*% values) >= threshold)
  }
  list(method = "seeded Monte Carlo two-sided within-voice swaps", voices = n, draws = draws,
       seed = seed, p_two_sided = (extreme + 1) / (draws + 1))
}

openprosody_confounding_audit <- function(clips, predictions = rep(NA_real_, length(clips))) {
  if (length(clips) != length(predictions)) stop("Supply one prediction per clip.", call. = FALSE)
  groups <- list()
  for (i in seq_along(clips)) {
    row <- clips[[i]]
    if (isTRUE(row$control)) next
    endpoint <- .binary_labels(row$expected)
    if (length(endpoint) != 1L || is.na(endpoint)) next
    scores <- lapply(row$scores, function(score) score$p_high)
    if (is.finite(predictions[i])) scores$classical_loso <- predictions[i]
    for (name in names(scores)) {
      p <- scores[[name]]
      if (length(p) != 1L || !is.numeric(p) || !is.finite(p) || p < 0 || p > 1) next
      for (feature in c("intensity_range_dbfs", "pitch_sd_hz")) {
        value <- row$acoustics[[feature]]
        if (length(value) != 1L || !is.numeric(value) || !is.finite(value)) next
        key <- paste(name, feature, sep = "/")
        for (group in c("pooled", paste0("engine/", row$engine), paste0("condition/", row$condition))) {
          groups[[group]][[key]] <- rbind(groups[[group]][[key]], c(value, abs(p - endpoint)))
        }
      }
    }
  }
  lapply(groups, function(measures) lapply(measures, function(pairs) {
    n <- nrow(pairs)
    rho <- if (n >= 3L && length(unique(pairs[, 1])) > 1L && length(unique(pairs[, 2])) > 1L) {
      stats::cor(pairs[, 1], pairs[, 2], method = "spearman")
    } else NA_real_
    list(n = n, rho = rho)
  }))
}
