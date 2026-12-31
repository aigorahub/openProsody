# Contribute a change

Describe the experiment or failure that the change addresses. Use a
synthetic fixture and a small local regression case. Put credentials in
the environment. Keep participant data, paid request caches, and
provider outputs out of a pull request unless they are cleared fixtures
with provenance and terms.

Set up Python 3.12 to 3.14 and Node 22 in a checkout.

```sh
python -m pip install -e '.[dashboard]'
python -m unittest discover -s tests -v
python scripts/sync_web_patterns.py --check
npm ci
npx playwright install chromium webkit
npm run test:web
```

If you change a packaged recipe or the decision rubric, update the web
copies with `python scripts/sync_web_patterns.py`. Run
`R CMD check --no-manual r/` for R changes and
`python scripts/parity_smoke.py` after installing the R package.
Set `_R_CHECK_FORCE_SUGGESTS_=false` when optional audio packages are absent.

Install `mkdocs-material` and run `mkdocs build --strict` to check the
public docs. Put runnable skill CLI examples in shell fences. CI executes
these snippets outside the checkout against both build artifacts with no
network access. Run the same smoke in an installed venv by invoking
`scripts/skill_smoke.py` with its Python under an OS network restriction.
The default test suite uses fixtures. Live checks are run separately.
