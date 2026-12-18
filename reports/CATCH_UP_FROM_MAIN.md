# Catch-up of audit/full-project-testing from main

- Date: 2026-12-19. Owner approval: زياد blanket approval 2026-12-18; ChatGPT recommended catch-up + diff review, no merge into main, no deploy, no force-push.
- Current state: audit snapshot catch-up commit `372bc92`, then image-upload commit `6f1fde4` (this report/test update ships in a following audit-branch commit — see git history). `main` is `8133340`.
- Historical divergence: audit 27 ahead / 22 behind in commit graph. This was a snapshot content catch-up, NOT a merge commit: ancestry remains diverged, while audit content is synchronized with main's platform content plus the audit corrections. PR #6 "Catch up audit branch with main" (head main `8133340`, base audit) could not be merged through GitHub (`405 Pull Request has merge conflicts`) and is superseded by this snapshot.
- Content comparison (main `8133340` vs audit before catch-up `9dfb5a4`): audit already contained all main platform content. Identical: README, scanner_downloads, api, vercel.json, most reports/tests/pages. Audit ahead with corrections: `app.py`, `analytics.py`, `byte.py` (default model `gemini-3.5-flash-lite`), `frontend/src/scanReport.js` (new), `api.js`, `i18n.jsx`, Dashboard/FullScan/HealthReport, health-honesty + Byte-model + scan-report tests, updated FINAL_ACCEPTANCE_AUDIT.
- Main-only items applied in the catch-up snapshot:
  1. Root `index.html` deleted on audit (main deleted it so Vercel serves React; identical copy remains as `legacy.html`, backend fallback uses `legacy.html`).
  2. Stale unreferenced dist bundle `frontend/dist/assets/index-7X_b3a3a.js` removed; dist rebuilt, `dist/index.html` references `index-nRJiiGgI.js` + `index-BPpewgb_.css`.
- Images resolved: `frontend/dist/assets/background.jpg` and `byte-avatar.png` were uploaded to the audit branch at `6f1fde4` (`frontend/public/assets` already had them). Asset paths verified: CSS references `/assets/background.jpg`, Byte references `/assets/byte-avatar.png`, backend serves `/assets/{path}` from `frontend/dist/assets`, and `vercel.json` includes `frontend/dist/assets/**` in function files with all routes rewritten to `api/index.py`. `tests/ui_acceptance.mjs` now fails acceptance if either dist image is missing or empty; local HTTP returned 200 for both in this run.
- Tests actually executed after catch-up (Linux, local only): frontend build OK (JS 334.46 kB, CSS 24.73 kB); Python **88 passed**; Node **18 passed**; UI acceptance **20/20** including both dist-image checks; Linux Full Scanner E2E passed (health/assets 200, scanner scan 200, token reuse 401, no-consent upload 400, consented upload 200 stored:false, Byte without key 503). No GitHub Actions CI run exists and CI success is NOT claimed.
- Remaining: live Gemini owner key/redeploy/test, real Windows/macOS hardware tests, CI workflows permission, and explicit owner approval before any merge/deploy.


Latest audit commit: a82c554 (images fixed, docs updated); comparison 27 ahead / 22 behind main 8133340.

## Current state (supersedes older references above)
- Branch: release/consistent-scan, head b690732, base main 8133340, comparison 3 ahead / 0 behind.
- PR #10 open, mergeable clean. PR #9 closed superseded.
- Tests locally executed: Python 88 passed, Node 18 passed, UI 20/20. No GitHub Actions CI run; Vercel status is not CI.
- Limitations: live Gemini untested, Windows/macOS real hardware untested.
