# Final Acceptance Audit — AUTHORITATIVE report

This is the single authoritative status report. Older reports
(CONSISTENT_SCAN_DATAFLOW, POST_MERGE_ACCEPTANCE, FULL_PROJECT_AUDIT,
FINAL_AUDIT_REPORT, CHATGPT_REVIEW) describe earlier states and are
superseded where they conflict with this file.

Updated: 2026-12-19, on `audit/full-project-testing` at snapshot
catch-up commit `372bc92` plus image-upload commit `6f1fde4` (this
report/test update ships in a following audit-branch commit — see git
history for its exact SHA). `main` is `8133340`. The historical commit
graph comparison was audit 27 ahead / 22 behind: the catch-up was a
snapshot content synchronization, NOT a merge commit, so ancestry
remains diverged while audit content includes main's platform content
plus the corrections below. No merge into main, rebase, force-push, or
deploy was made for this update.

## Images / asset paths (resolved)
`frontend/dist/assets/background.jpg` and
`frontend/dist/assets/byte-avatar.png` are now present on the audit
branch (uploaded at `6f1fde4`; `frontend/public/assets` already had
them, and Vite copies them into dist on build). Code references match:
CSS uses `/assets/background.jpg`, Byte uses `/assets/byte-avatar.png`,
the backend serves `/assets/{path}` from `frontend/dist/assets`, and
`vercel.json` includes `frontend/dist/assets/**` in the function files
with all routes rewritten to `api/index.py`.
`tests/ui_acceptance.mjs` now has explicit acceptance checks that fail
if either dist image is missing or empty. Local HTTP check in this run:
both assets returned 200 (`image/jpeg` 84,136 bytes; `image/png`
108,222 bytes).

## Health methodology (corrected)
Three separate categories, identical in frontend
(`frontend/src/scanReport.js`) and backend (`app.py` analyze_core +
`/api/full-scan-report`):
- Hardware HEALTH indicators: measured battery health, disk wear, SMART.
  Only these contribute to Overall Health (weights battery .55 /
  storage .45, renormalized). Fewer than two => score null +
  insufficient-data explanation naming the contributors required.
- Capacity/performance indicators: RAM capacity, free storage space.
  Shown with their own indicator score / capacity warning; never health.
- Operating conditions: measured CPU/GPU temperature at scan time,
  with context; not a long-term diagnosis; never counted.
Reports saved under the old methodology are re-derived on read so a
misleading old Overall Health score cannot survive.
Tests prove RAM capacity + free disk space (+ temperature) alone cannot
create a hardware health score, frontend and backend.

## Byte
Default model is `gemini-3.5-flash-lite` (the previous
`gemini-2.0-flash` default was shut down); `GEMINI_MODEL` env override
kept. Mocked tests cover missing key (503), invalid key (403/401),
unsupported model (404), successful response, quota (429), network
error — no real key used or present in code. Live Gemini remains
untested in this environment; the owner manages the key + deployment
authorization directly in Vercel (a key exposed in chat must be
rotated, never reused). Scan context is sent only with explicit
per-message consent (frontend + backend allowlists).

## Tests actually executed (Linux, this update)
- Frontend build: OK (JS 334.46 kB, CSS 24.73 kB; both dist images
  present after build). Duplicate i18n-key warnings only.
- Python: **88 passed** (`.venv/bin/python -m pytest tests -q`)
- Node: **18 passed** (reports + Byte privacy + scan-report)
- UI acceptance (headless Chrome, `tests/ui_acceptance.mjs`): **20/20**
  including the two new dist-image existence checks; pages, AR rtl /
  EN ltr, report restored after reopen, Byte consent from actual
  request bodies (off=null, on=sanitized, resets after success AND
  failure, disabled while awaiting).
- Linux Full Scanner E2E (real backend + real scanner process):
  health 200 frontend=react; both `/assets/*` images 200; Byte without
  key 503; browser-scan 200 with health score null/insufficient;
  scanner scan 200 (real CPU/RAM on this VM, unavailable values listed
  honestly); token reuse 401; upload without consent 400; consented
  upload 200 stored:false with health score null/insufficient and
  RAM/free-space reported only as capacity indicators.

## Device isolation — precise wording
The UI test uses two separate browser contexts/profiles on ONE test
machine. That demonstrates browser-profile isolation of IndexedDB
reports; it does NOT prove testing on two separate physical laptops.
Linux scanner testing is real (above). Real Windows and macOS hardware
testing remains outstanding (parser fixtures only).

## CI
No GitHub Actions run exists for this branch state; workflow push is
blocked by the integration's missing `workflows` permission (403).
CI success is NOT claimed. A Vercel status check is not a substitute
for GitHub Actions test execution. Test numbers above are local only.

## Remaining blockers
1. High: live Byte needs owner-managed `GEMINI_API_KEY` in Vercel +
   redeploy + live AR/EN test (exposed chat key must be rotated).
2. High: Windows/macOS Full Scanner unverified on real hardware.
3. Medium: no CI (workflows permission); results above are local.
4. Medium: commit ancestry remains diverged (snapshot catch-up, not a
   merge commit); any merge/deploy needs explicit owner approval.


Latest audit commit: a82c554 (images fixed, docs updated); comparison 27 ahead / 22 behind main 8133340.

## Current state (supersedes older references above)
- Branch: release/consistent-scan, head b690732, base main 8133340, comparison 3 ahead / 0 behind.
- PR #10 open, mergeable clean. PR #9 closed superseded.
- Tests locally executed: Python 88 passed, Node 18 passed, UI 20/20. No GitHub Actions CI run; Vercel status is not CI.
- Limitations: live Gemini untested, Windows/macOS real hardware untested.
