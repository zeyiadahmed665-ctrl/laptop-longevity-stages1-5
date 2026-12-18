# Consistent scan data flow + honest health analysis

Branch: `audit/full-project-testing` only. No main/merge/deploy.

## Root cause of inconsistent pages
Three different payload shapes were saved/shown independently:
- Dashboard used live `/api/local` + `/api/analyze` only; on the public
  site it showed visitor info but empty cards/score.
- Health Report used `/api/analyze`; on the public site it dumped the
  latest saved payload as raw JSON.
- Full Scan saved raw payloads (browser / local-agent / Full Scanner v2)
  with different fields; Full Scanner reports had no score/insights until
  an optional upload.
- `analyze_core` generated thermal-paste, fan, silicon and "90% SSD life"
  risks/actions and a weighted score from assumed age/hours even with no
  measurements (browser scan included).

## Fix
- `frontend/src/scanReport.js`: canonical `ll-scan-v1` report
  (kind, scannedAt, device, components with value/score/kind/basis,
  fields, health, insights, recommendations, unavailable + reasons,
  measuredPct, confidence, raw). Legacy payloads normalize on read;
  unsupported legacy risks/actions are filtered out.
- New scans (browser, local-agent, Full Scanner v2) are saved canonical
  in IndexedDB. Dashboard, Full Scan (restores latest on open), Health
  Report and Byte (consent-only) all read the same latest canonical scan.
  Live readings are supplementary only.
- Health methodology (corrected 2026-12-19, see
  FINAL_ACCEPTANCE_AUDIT.md — the authoritative report): Overall Health
  only from measured hardware-health indicators (battery health, disk
  wear, SMART; weights .55/.45). RAM capacity and free space are
  capacity/performance indicators; CPU temperature is an operating
  condition. Neither counts toward health. Fewer than two health
  indicators => score null + insufficient-data explanation.
- Backend: paste/fan advice only on measured temperature >= 80/90C with
  conditional wording; no paste/fan/silicon/SSD-90% lifespan risks,
  actions, evidence rows or card notes. Browser RAM is estimated and
  never counts as measured.
- Byte: context is the canonical latest scan (health/components/insights)
  through the existing consent + allowlist (frontend and backend).
  Gemini HTTP errors are distinguished honestly (rejected key/model,
  quota, unreachable) without echoing key/body; scan/report keep working
  when Byte is unavailable. Live Byte still needs `GEMINI_API_KEY` set by
  the owner in Vercel Production env vars + redeploy (a key exposed in
  chat must be rotated, never used).

## Tests actually executed (Linux)
- Python: 88 passed (incl. `tests/test_health_honesty.py`, `tests/test_byte_model.py`).
- Node: 18 passed (incl. new `tests/frontend_scan_report.test.mjs`:
  canonical scoring, browser insufficient-data, reopen restore, device
  isolation, legacy claim filtering).
- Frontend build: OK.
- Real E2E: cloud-mode backend + actual Full Scanner process:
  browser-scan score null/insufficient with no unsupported risks;
  scanner 200 with real CPU/RAM, token reuse 401; consented upload
  stored:false; upload without consent 400; Byte without key 503.
  (Earlier 86-score E2E used the old methodology; superseded.)
- Chrome headless UI acceptance: 18/18 (pages, AR/EN RTL/LTR, restore,
  Byte consent from real request bodies, browser-profile isolation on
  one test machine — not two physical laptops).

## Remaining blockers
- Live Gemini: owner must rotate the exposed key and set a new
  `GEMINI_API_KEY` in Vercel, then redeploy; not tested live here.
- Windows/macOS Full Scanner: not tested on real devices.
- CI: workflow push still blocked by GitHub workflows permission.
