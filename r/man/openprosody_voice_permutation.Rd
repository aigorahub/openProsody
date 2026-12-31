\name{openprosody_voice_permutation}
\alias{openprosody_voice_permutation}
\alias{openprosody_voice_sign_test}
\title{Voice-Grouped Permutation and Sign Tests}
\description{
Test paired high-versus-low vocal contrasts treating each independent speaker
voice as the statistical unit.
}
\usage{
openprosody_voice_permutation(differences, seed = 0L)
openprosody_voice_sign_test(differences)
}
\arguments{
\item{differences}{Numeric or decimal-string vector with one paired contrast
per independent voice, or a list of such vectors to average multiple paired
text contrasts within each voice before testing.}
\item{seed}{Finite numeric seed used when more than 20 independent voices
trigger Monte Carlo sampling.}
}
\details{
Contrasts with absolute value at most \code{1e-12} are treated as exact ties.
For 4 to 20 independent voices, \code{openprosody_voice_permutation()}
enumerates all \code{2^n} within-voice sign swaps using exact shared-denominator
integer arithmetic so repeating decimal averages (such as thirds) preserve
exact ties. Above 20 voices, it draws 100,000 random sign swaps with an add-one
correction and restores \code{.Random.seed} on exit so the caller's random
number stream is unchanged.

\code{openprosody_voice_sign_test()} counts positive wins, negative losses,
and ties across voices and runs a two-sided exact binomial test excluding ties.
}
\value{
\code{openprosody_voice_permutation()} returns a named list. When fewer than
four voices are supplied, it contains \code{status}
(\code{"not enough voices"}) and integer \code{voices}. For 4 to 20 voices, it
contains \code{method}, \code{voices}, \code{draws}, \code{p_two_sided}, and
\code{no_ties_lower_bound}. Above 20 voices, it contains \code{method},
\code{voices}, \code{draws}, \code{seed}, and \code{p_two_sided}.

\code{openprosody_voice_sign_test()} returns a named list with integer
\code{wins}, \code{losses}, \code{ties}, and numeric \code{p_two_sided}.
}
\examples{
openprosody_voice_sign_test(c(0.3, 0.1, -0.2, 0))
openprosody_voice_permutation(c("0.3", "0.1", "-0.2", "0"))
openprosody_voice_permutation(list(c(1, 0, 0), c(1, 1, 0),
                                   c(-1, -1, -1), c(-0.4, -0.4, -0.4)))
}
