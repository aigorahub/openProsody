\name{read_praat_textgrid}
\alias{read_praat_textgrid}
\title{Read a Praat TextGrid File}
\description{
Parse interval tiers and point tiers from standard long-form and short-form
'Praat' 'TextGrid' text files encoded in UTF-8 or UTF-16.
}
\usage{
read_praat_textgrid(path)
}
\arguments{
\item{path}{Character scalar path to a 'Praat' 'TextGrid' file.}
}
\details{
Supports both \code{IntervalTier} and \code{TextTier} entries in long
(\code{ooTextFile}) and short (\code{ooTextFile short}) formats, decodes
doubled quotation marks, and handles multiline quoted labels. Point tier
entries are returned with \code{start} equal to \code{end}.
}
\value{
A data frame with one row per interval or point and four columns:
\describe{
  \item{\code{tier}}{Character tier name.}
  \item{\code{start}}{Numeric start time in seconds.}
  \item{\code{end}}{Numeric end time in seconds.}
  \item{\code{text}}{Character interval label or point mark.}
}
}
\examples{
local({
  tg <- tempfile(fileext = ".TextGrid")
  on.exit(unlink(tg), add = TRUE)

  writeLines(c(
    'File type = "ooTextFile short"',
    '"TextGrid"', '0', '1.5', '<exists>', '1',
    '"IntervalTier"', '"speaker"', '0', '1.5', '1',
    '0.2', '1.2', '"hello"'
  ), tg)

  read_praat_textgrid(tg)
})
}
