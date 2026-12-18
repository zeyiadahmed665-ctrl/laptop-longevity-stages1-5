# CI setup — why there is no GitHub Actions run yet

## Problem
Pushing `.github/workflows/tests.yml` through the GitHub connector returns
`403 Resource not accessible by integration`. The connector integration lacks
the **workflows** permission, which GitHub requires to create or update
workflow files. No CI run exists; CI success is **not** claimed. Local results
(Python + Node, see FINAL_ACCEPTANCE_AUDIT.md) are the only verification so far.

## Exact steps for زياد (GitHub UI, ~2 minutes)
1. Open https://github.com/zeyiadahmed665-ctrl/laptop-longevity-stages1-5
2. Branch selector → `audit/full-project-testing` (or `main` after merge).
3. **Actions** tab → **New workflow** → **set up a workflow yourself**.
4. Name the file `tests.yml`, delete the template, paste the YAML below.
5. **Commit changes** → commit directly to the branch.
6. **Actions** tab → the `tests` workflow should start automatically; open the
   run and confirm both Python and Node steps are green.
7. Alternative: grant the Muse GitHub integration the workflows permission in
   the GitHub App settings, then the next push creates the file automatically.
   Only grant this if you are comfortable; the UI route needs no new permission.

## Ready workflow YAML (`.github/workflows/tests.yml`)
```yaml
name: tests
on:
  push:
    branches: [audit/full-project-testing, main]
  pull_request:
jobs:
  pytest:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements.txt pytest httpx
      - name: Run Python tests
        run: python -m pytest tests -q
      - uses: actions/setup-node@v4
        with:
          node-version: "22"
      - name: Run frontend report-store tests
        run: node --test tests/frontend_reports.test.mjs tests/frontend_byte_privacy.test.mjs
```
