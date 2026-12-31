\name{openprosody_run_cli}
\alias{openprosody_run_cli}
\title{Invoke the Companion Python Command Line Tool}
\description{
Run an installed \code{openprosody} 'Python' executable with explicit argument
boundaries and capture its exit status and combined standard output and error.
}
\usage{
openprosody_run_cli(args, executable = Sys.which("openprosody"))
}
\arguments{
\item{args}{Character vector of command line arguments. Pass each argument as
its own vector element.}
\item{executable}{Character scalar path to an installed \code{openprosody}
executable. Defaults to \code{Sys.which("openprosody")}.}
}
\details{
Statistical analysis in this package requires no 'Python' installation. This
wrapper is provided for workflows that also synthesize audio or render
recording conditions through the companion 'Python' package.
}
\value{
A named list with two elements:
\describe{
  \item{\code{status}}{Integer process exit code (\code{0L} on success).}
  \item{\code{output}}{Character vector of combined standard output and
    standard error lines.}
}
}
\examples{
if (nzchar(Sys.which("openprosody"))) {
  openprosody_run_cli(c("--help"))
}
}
