# Final Acceptance Audit — AUTHORITATIVE report

This is the single authoritative status report. Older reports
(CONSISTENT_SCAN_DATAFLOW, POST_MERGE_ACCEPTANCE, FULL_PROJECT_AUDIT,
FINAL_AUDIT_REPORT, CHATGPT_REVIEW) describe earlier states and are
superseded where they conflict with this file.

Updated: 2026-12-19, after ChatGPT review corrections on
`audit/full-project-testing` (parent commit `6503b7e`; this report ships
in the correction commit — see git history for its exact SHA).
Branch vs `main`: diverged (review comparison: audit 19 ahead / 22
behind at `6503b7e`). No merge/rebase/force-push/deploy/main change was
made for these corrections, and the branch was not updated from main.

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
Default model is now `gemini-3.5-flash-lite` (the previous
`gemini-2.0-flash` default was shut down); `GEMINI_MODEL` env override
kept. Mocked tests cover missing key (503), invalid key (403/401),
unsupported model (404), successful response, quota (429), network
error — no real key used or present anywhere. Live Gemini remains
untested here; the owner manages the key + deployment authorization
directly in Vercel. Scan context is sent only with explicit per-message
consent (frontend + backend allowlists).

## Tests actually executed (Linux, this correction)
- Python: **88 passed** (`.venv/bin/python -m pytest tests -q`)
- Node: **18 passed** (scan-report 7 + reports + Byte privacy)
- Frontend build: OK (JS 334.44 kB, CSS 24.73 kB)
- UI acceptance (headless Chrome, `tests/ui_acceptance.mjs`): **18/18**
  pages, AR rtl / EN ltr, report restored after reopen, Byte consent
  from actual request bodies (off=null, on=sanitized, resets after
  success AND failure, disabled while awaiting).
- Linux Full Scanner E2E (real backend + real scanner process):
  health 200 frontend=react; Byte without key 503; browser-scan 200;
  scanner scan 200 (real CPU/RAM on this VM); token reuse 401; upload
  without consent 400; consented upload 200 stored:false with health
  score null/insufficient (VM has no battery/wear) and RAM/free-space
  reported only as capacity indicators.

## Device isolation — precise wording
The UI test uses two separate browser contexts/profiles on ONE test
machine. That demonstrates browser-profile isolation of IndexedDB
reports; it does NOT prove testing on two separate physical laptops.
Linux scanner testing is real (above). Real Windows and macOS hardware
testing remains outstanding (parser fixtures only).

## CI
No GitHub Actions run exists for `6503b7e` or this correction; workflow
push is blocked by the integration's missing `workflows` permission
(403). CI success is NOT claimed. A Vercel status check is not a
substitute for GitHub Actions test execution.

## Remaining blockers
1. High: live Byte needs owner-set `GEMINI_API_KEY` in Vercel +
   redeploy + live AR/EN test (exposed chat key must be rotated).
2. High: Windows/macOS Full Scanner unverified on real hardware.
3. Medium: no CI (workflows permission); results above are local.
4. Medium: branch diverged from main; any catch-up/merge/deploy needs
   explicit owner approval.
