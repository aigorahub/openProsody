\name{openprosody_auc}
\alias{openprosody_auc}
\alias{openprosody_loso_folds}
\alias{openprosody_confounding_audit}
\title{Speaker-Grouped Folds, AUC, and Confounding Audits}
\description{
Compute rank-based ROC AUC, construct overlap-aware leave-one-speaker-out
cross-validation folds, and audit acoustic confounding within engines and
recording conditions.
}
\usage{
openprosody_auc(labels, scores)
openprosody_loso_folds(clips)
openprosody_confounding_audit(clips, predictions = rep(NA_real_, length(clips)))
}
\arguments{
\item{labels}{Binary outcomes given as \code{"low"}/\code{"high"},
\code{0}/\code{1}, or logical values.}
\item{scores}{Numeric vector of predicted scores, one per outcome.}
\item{clips}{List of clip records from \code{\link{read_openprosody_clips}}.
For \code{openprosody_loso_folds()}, a data frame with \code{target_speaker}
and list column \code{speaker_ids} is also accepted.}
\item{predictions}{Optional numeric vector of out-of-fold acoustic
probabilities, one per clip, included under \code{classical_loso} when finite.}
}
\details{
\code{openprosody_auc()} computes the Mann-Whitney ROC AUC using average ranks
for tied scores and returns \code{NA_real_} when either class is absent.

\code{openprosody_loso_folds()} produces one-based train and test indices for
each unique \code{target_speaker}, purging from the training set every clip
containing any speaker heard in that fold's test clips (including overlapping
speakers).

\code{openprosody_confounding_audit()} excludes unlabeled control clips
(\code{control = TRUE}) and computes Spearman correlations between absolute
prediction error and \code{intensity_range_dbfs} or \code{pitch_sd_hz}, pooled
and stratified by engine and recording condition.
}
\value{
\code{openprosody_auc()} returns a numeric scalar AUC in \code{[0, 1]} or
\code{NA_real_} when one class is missing.

\code{openprosody_loso_folds()} returns an unnamed list of fold lists, each
with elements \code{speaker} (character), \code{train} (integer indices), and
\code{test} (integer indices).

\code{openprosody_confounding_audit()} returns a nested named list keyed by
stratum (\code{"pooled"}, \code{"engine/<name>"}, \code{"condition/<name>"})
and then \code{"<scorer>/<feature>"}, where each leaf is a list containing
integer \code{n} and numeric Spearman \code{rho}.
}
\examples{
openprosody_auc(c("low", "high", "low", "high"), c(0.1, 0.8, 0.4, 0.9))

clips <- list(
  list(
    target_speaker = "a", speaker_ids = c("a", "b"),
    expected = "high", engine = "gemini", condition = "studio",
    scores = list(direct_audio = list(p_high = 0.9)),
    acoustics = list(intensity_range_dbfs = 18.2, pitch_sd_hz = 28.4)
  ),
  list(
    target_speaker = "b", speaker_ids = c("b", "c"),
    expected = "low", engine = "gemini", condition = "studio",
    scores = list(direct_audio = list(p_high = 0.2)),
    acoustics = list(intensity_range_dbfs = 12.0, pitch_sd_hz = 19.1)
  ),
  list(
    target_speaker = "c", speaker_ids = "c",
    expected = "high", engine = "gemini", condition = "studio",
    scores = list(direct_audio = list(p_high = 0.8)),
    acoustics = list(intensity_range_dbfs = 16.5, pitch_sd_hz = 24.0)
  )
)

openprosody_loso_folds(clips)
openprosody_confounding_audit(clips)
}
