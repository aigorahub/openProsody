.textgrid_string <- function(line) {
  if (!startsWith(line, '"') || !endsWith(line, '"') || nchar(line) < 2L) stop("Invalid TextGrid quoted string.", call. = FALSE)
  gsub('""', '"', substr(line, 2L, nchar(line) - 1L), fixed = TRUE)
}

.textgrid_row <- function(tier, start, end, text) {
  if (!is.finite(start) || !is.finite(end) || start < 0 || end < start) {
    stop("Invalid TextGrid interval.", call. = FALSE)
  }
  data.frame(tier = tier, start = start, end = end, text = text, stringsAsFactors = FALSE)
}

.textgrid_long <- function(lines) {
  rows <- list()
  tier <- NULL
  start <- end <- NA_real_
  active <- FALSE
  for (line in lines) {
    if (grepl("^item *\\[[0-9]+\\]", line)) {
      tier <- NULL
      active <- FALSE
    } else if (startsWith(line, "name")) {
      tier <- .textgrid_string(trimws(sub("^[^=]*=", "", line)))
    } else if (grepl("^(intervals|points) *\\[[0-9]+\\]", line)) {
      active <- TRUE
      start <- end <- NA_real_
    } else if (active && grepl("^(xmin|xmax|number|text|mark) *=", line)) {
      key <- trimws(sub("=.*$", "", line))
      value <- trimws(sub("^[^=]*=", "", line))
      if (identical(key, "number")) {
        start <- end <- as.numeric(value)
      } else if (identical(key, "xmin")) {
        start <- as.numeric(value)
      } else if (identical(key, "xmax")) {
        end <- as.numeric(value)
      } else {
        if (is.null(tier)) stop("TextGrid entry has no tier name.", call. = FALSE)
        rows[[length(rows) + 1L]] <- .textgrid_row(tier, start, end, .textgrid_string(value))
        active <- FALSE
      }
    }
  }
  if (active) stop("Incomplete TextGrid entry.", call. = FALSE)
  rows
}

.textgrid_short <- function(lines) {
  marker <- match("<exists>", lines)
  if (is.na(marker)) return(list())
  cursor <- marker + 1L
  read_field <- function() {
    if (cursor > length(lines)) stop("Incomplete TextGrid file.", call. = FALSE)
    value <- lines[[cursor]]
    cursor <<- cursor + 1L
    value
  }
  count <- function() {
    value <- suppressWarnings(as.numeric(read_field()))
    if (!is.finite(value) || value < 0 || value != trunc(value) || value > length(lines)) {
      stop("Invalid TextGrid entry count.", call. = FALSE)
    }
    value
  }
  rows <- list()
  for (i in seq_len(count())) {
    type <- .textgrid_string(read_field())
    tier <- .textgrid_string(read_field())
    read_field()
    read_field()
    if (!type %in% c("IntervalTier", "TextTier")) stop("Unsupported TextGrid tier.", call. = FALSE)
    for (j in seq_len(count())) {
      start <- as.numeric(read_field())
      end <- if (type == "IntervalTier") as.numeric(read_field()) else start
      rows[[length(rows) + 1L]] <- .textgrid_row(tier, start, end, .textgrid_string(read_field()))
    }
  }
  rows
}

.textgrid_lines <- function(path) {
  prefix <- readBin(path, "raw", 3L)
  lead <- as.integer(prefix)
  encoding <- if (length(lead) >= 2L && identical(lead[1:2], c(255L, 254L))) {
    "UTF-16LE"
  } else if (length(lead) >= 2L && identical(lead[1:2], c(254L, 255L))) {
    "UTF-16BE"
  } else "UTF-8"
  connection <- file(path, open = "r", encoding = encoding)
  on.exit(close(connection), add = TRUE)
  raw_lines <- readLines(connection, warn = FALSE)
  if (length(raw_lines)) raw_lines[1] <- sub("^\ufeff", "", raw_lines[1], perl = TRUE)
  prepared <- character()
  quoted <- FALSE
  current <- ""
  for (line in raw_lines) {
    if (quoted) current <- paste0(current, "\n", line) else current <- trimws(line)
    quotes <- lengths(regmatches(line, gregexpr('"', line, fixed = TRUE)))
    quoted <- xor(quoted, quotes %% 2L != 0L)
    if (!quoted && nzchar(current)) prepared <- c(prepared, trimws(current))
  }
  if (quoted) stop("Unterminated TextGrid quoted string.", call. = FALSE)
  prepared
}

read_praat_textgrid <- function(path) {
  lines <- .textgrid_lines(path)
  if (!length(lines) || !any(grepl("TextGrid", utils::head(lines, 3)))) {
    stop("Expected a Praat TextGrid file.", call. = FALSE)
  }
  rows <- if (any(grepl("^item *\\[", lines))) .textgrid_long(lines) else .textgrid_short(lines)
  if (length(rows)) return(do.call(rbind, rows))
  data.frame(tier = character(), start = numeric(), end = numeric(), text = character())
}
