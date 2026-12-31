.read_manifest <- function(path, filename, component) {
  if (length(path) != 1L || is.na(path)) stop("Supply one manifest path.", call. = FALSE)
  if (dir.exists(path)) path <- file.path(path, filename)
  manifest <- jsonlite::fromJSON(path, simplifyVector = FALSE)
  if (!is.list(manifest) || !identical(as.integer(manifest$schema_version), 1L) ||
      !is.list(manifest[[component]])) {
    stop("Invalid or unsupported openProsody manifest.", call. = FALSE)
  }
  manifest
}

read_openprosody_run <- function(path) {
  .read_manifest(path, "manifest.json", "clips")
}

read_openprosody_clips <- function(path) {
  read_openprosody_run(path)$clips
}

read_openprosody_dialogue <- function(path) {
  .read_manifest(path, "dialogue_manifest.json", "turns")
}

openprosody_run_cli <- function(args, executable = Sys.which("openprosody")) {
  if (!is.character(args) || anyNA(args) ||
      length(executable) != 1L || is.na(executable) || !nzchar(executable)) {
    stop("Supply command arguments and an installed openprosody executable.", call. = FALSE)
  }
  output <- suppressWarnings(system2(executable, shQuote(args), stdout = TRUE, stderr = TRUE))
  status <- attr(output, "status")
  list(status = if (is.null(status)) 0L else status, output = as.vector(output))
}

openprosody_sousa_context <- function() {
  path <- system.file("extdata", "sousa_table2.json", package = "openprosody", mustWork = TRUE)
  jsonlite::fromJSON(path, simplifyVector = FALSE)
}

openprosody_lme4_formula <- function(response = "score",
                                    fixed = c("condition", "level"),
                                    speaker = "speaker_id") {
  if (length(response) != 1L || length(speaker) != 1L ||
      !all(grepl("^[.A-Za-z][.A-Za-z0-9_]*$", c(response, speaker)))) {
    stop("Response and speaker must be column names.", call. = FALSE)
  }
  stats::reformulate(c(fixed, paste0("(1 | ", speaker, ")")), response = response)
}
