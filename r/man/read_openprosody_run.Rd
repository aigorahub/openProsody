\name{read_openprosody_run}
\alias{read_openprosody_run}
\alias{read_openprosody_clips}
\alias{read_openprosody_dialogue}
\title{Read Study and Conversation Manifests}
\description{
Read JSON manifests written by 'openProsody' clip runs and multi-speaker
conversation scenes.
}
\usage{
read_openprosody_run(path)
read_openprosody_clips(path)
read_openprosody_dialogue(path)
}
\arguments{
\item{path}{Character scalar giving the path to a manifest JSON file or the
run directory containing \code{manifest.json} (for clip runs) or
\code{dialogue_manifest.json} (for scenes).}
}
\details{
Each reader validates that \code{schema_version} equals \code{1} and that the
expected top-level list component (\code{clips} or \code{turns}) is present.
}
\value{
\code{read_openprosody_run()} returns a named list containing the parsed clip
run manifest, including \code{schema_version}, \code{plan_hash},
\code{paid_calls}, and \code{clips}.

\code{read_openprosody_clips()} returns the \code{clips} list of per-clip
records extracted from a run manifest.

\code{read_openprosody_dialogue()} returns a named list containing the parsed
scene manifest, including \code{schema_version} and \code{turns} with sample
offsets and overlapping speaker identifiers.
}
\examples{
local({
  run_dir <- tempfile("openprosody-run-")
  dir.create(run_dir)
  on.exit(unlink(run_dir, recursive = TRUE), add = TRUE)

  jsonlite::write_json(
    list(
      schema_version = 1L,
      clips = list(list(id = "c1", target_speaker = "s1", speaker_ids = "s1"))
    ),
    file.path(run_dir, "manifest.json"),
    auto_unbox = TRUE
  )
  jsonlite::write_json(
    list(
      schema_version = 1L,
      turns = list(list(turn_id = "t1", speaker_id = "s1",
                        start_sample = 0L, end_sample = 2400L))
    ),
    file.path(run_dir, "dialogue_manifest.json"),
    auto_unbox = TRUE
  )

  run <- read_openprosody_run(run_dir)
  clips <- read_openprosody_clips(run_dir)
  dialogue <- read_openprosody_dialogue(run_dir)
  list(n_clips = length(clips), end_sample = dialogue$turns[[1]]$end_sample)
})
}
