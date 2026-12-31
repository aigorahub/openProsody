\name{openprosody_sousa_context}
\alias{openprosody_sousa_context}
\alias{openprosody_lme4_formula}
\title{Human Acoustic Reference Context and Mixed-Effects Formula Helper}
\description{
Load published human acoustic reference values from Sousa et al. (2026) Table 2
and build a speaker-random-intercept mixed-effects formula for 'lme4'.
}
\usage{
openprosody_sousa_context()
openprosody_lme4_formula(response = "score", fixed = c("condition", "level"),
                         speaker = "speaker_id")
}
\arguments{
\item{response}{Character scalar response column name.}
\item{fixed}{Character vector of fixed-effect predictor terms.}
\item{speaker}{Character scalar speaker grouping column name for the random
intercept.}
}
\value{
\code{openprosody_sousa_context()} returns a named list parsed from the
bundled \code{sousa_table2.json} reference file containing source metadata and
published feature means and standard deviations.

\code{openprosody_lme4_formula()} returns a base R \code{\link[stats]{formula}}
object with a \code{(1 | speaker)} random intercept ready to pass to
\code{lme4::lmer()} or \code{lme4::lFormula()}.
}
\references{
Sousa, P. M., et al. (2026). Food Research International.
\doi{10.1016/j.foodres.2026.119483}
}
\examples{
ctx <- openprosody_sousa_context()
names(ctx$features)

openprosody_lme4_formula("liking", c("condition", "level"), "voice")
}
