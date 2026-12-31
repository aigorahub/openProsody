\name{openprosody}
\alias{openprosody}
\alias{read_openprosody_run}
\alias{read_openprosody_clips}
\alias{read_openprosody_dialogue}
\alias{read_praat_textgrid}
\alias{openprosody_run_cli}
\alias{openprosody_auc}
\alias{openprosody_voice_permutation}
\alias{openprosody_voice_sign_test}
\alias{openprosody_loso_folds}
\alias{openprosody_confounding_audit}
\alias{openprosody_sousa_context}
\alias{openprosody_lme4_formula}
\title{Read and Evaluate Prosody Studies}
\description{
Read study output, inspect speaker-held-out folds, and evaluate voice scores
from the original labels and a shared set of predictions.
}
\usage{
read_openprosody_run(path)
read_openprosody_clips(path)
read_openprosody_dialogue(path)
read_praat_textgrid(path)
openprosody_run_cli(args, executable = Sys.which("openprosody"))
openprosody_auc(labels, scores)
openprosody_voice_permutation(differences, seed = 0L)
openprosody_voice_sign_test(differences)
openprosody_loso_folds(clips)
openprosody_confounding_audit(clips, predictions = rep(NA_real_, length(clips)))
openprosody_sousa_context()
openprosody_lme4_formula(response = "score", fixed = c("condition", "level"),
                        speaker = "speaker_id")
}
\arguments{
\item{path}{Path to a manifest or its containing directory. For TextGrid, supply a text file path.}
\item{args}{Character vector of Python CLI arguments. Pass each argument as one element.}
\item{executable}{Path to the installed Python CLI.}
\item{labels}{Binary outcomes as 0 and 1 or low and high.}
\item{scores}{One numeric score per outcome.}
\item{differences}{One paired contrast per independent voice, as finite numbers or decimal strings.
Use a list of vectors to average several paired text contrasts per voice before
permutation. The exact test uses a shared integer denominator for those averages.}
\item{seed}{Seed for the Monte Carlo test.}
\item{clips}{Clip records from the package reader. Fold construction also accepts a data frame
with a target speaker column and a list column of constituent speakers.}
\item{predictions}{One optional out-of-fold acoustic probability per clip.}
\item{response}{Response column name.}
\item{fixed}{Character vector of fixed effect terms.}
\item{speaker}{Column name for the random intercept.}
}
\details{
The TextGrid reader supports interval and point tiers in standard long and
short text forms. A point has an equal start and end time.
Fold indices are one-based. A fold excludes all speakers heard in its test
clips, including overlaps. AUC uses average ranks for tied scores.
The exact two-sided permutation enumerates each within-voice swap for up to
20 independent voices. Contrasts with magnitude at most 1e-12 are ties.
The sign test excludes tied contrasts. Above 20 voices the permutation uses
100000 random swaps with an add-one correction. Seeded draws are reproducible
within each language.
The Python and R parity contract uses shared out-of-fold predictions. R can
compute the folds and metrics without fitting the Python model or rendering audio.
}
\value{
The manifest readers return lists and the TextGrid reader returns a data frame.
The CLI wrapper returns its exit status and output. AUC returns a number or
an unavailable value. The paired tests and audit return named result lists.
The fold helper returns a list of train and test indices. The reference helper
returns the Sousa Table 2 values. The mixed effects helper returns a formula.
}
\examples{
openprosody_auc(c("low", "high"), c(0.2, 0.8))
openprosody_voice_sign_test(c(0.3, 0.1, -0.2, 0))
openprosody_voice_permutation(c("0.3", "0.1", "-0.2", "0"))
openprosody_lme4_formula()
}
