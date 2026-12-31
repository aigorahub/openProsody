# Contribute a change

Start by describing the experiment or failure your change addresses, and
include a synthetic fixture with a small local regression test. Keep
credentials in environment variables, and leave participant data, paid
request caches, and provider outputs out of pull requests unless they are
cleared fixtures with provenance and license terms.

Set up Python 3.12 through 3.14 and Node 22 in your checkout, then run
the local test suites.

```sh
python -m pip install -e '.[dashboard]'
python -m unittest discover -s tests -v
python scripts/sync_web_patterns.py --check
npm ci
npx playwright install chromium webkit
npm run test:web
```

Whenever you edit a packaged recipe or the decision rubric, refresh the
web copies with `python scripts/sync_web_patterns.py`. For R changes, run
`R CMD check --no-manual r/` (setting `_R_CHECK_FORCE_SUGGESTS_=false`
when optional audio packages are absent) and run
`python scripts/parity_smoke.py` after installing the R package.

To verify the documentation, install `mkdocs-material` and run
`mkdocs build --strict`. Place runnable skill CLI examples inside shell
fences so CI can execute them outside the checkout against both built
distributions with no network access. You can run the same smoke check
locally by invoking `scripts/skill_smoke.py` from an installed virtual
environment under an OS network restriction. The default test suite runs
on fixtures, and live provider checks are kept separate.
