# Production Runtime Bug Audit + Local-to-Web Parity

Date: 2026-12-19. Branch: `fix/production-runtime-audit` (PR #12).
Main verified: `a31cd3d` (PR #11 merge). Production
https://laptop-longevity-stages1-5.vercel.app serves bundle
`index-CoUmh6AZ.js`, which is exactly the dist asset added in `a31cd3d`;
`/api/health` = frontend react, cloud mode. That is the Production URL,
not a Preview deployment. No merge/deploy/main change made.

## 1. Files causing the errors
- React #31: `frontend/src/scanReport.js` (`hardwareRows`), rendered by
  `frontend/src/components/HardwareRows.jsx`.
- CORS 127.0.0.1:8000: `frontend/src/api.js` (`agentFetch` fallback),
  triggered on load by `frontend/src/pages/Dashboard.jsx`.
- WebGL warning: `frontend/src/api.js` (`detectVisitor`).

## 2. Root causes
1. Local-agent analysis payload has `model: {keys, f, r, confidence}`
   (wear model, app.py) and `device: "<model/os string>"`.
   `hardwareRows` used `d.model || raw.model`, so for local-agent scans it
   rendered the wear-model object as a React child → error #31.
2. `agentFetch` fell back to `http://127.0.0.1:8000` whenever the cloud
   call failed, including on the public HTTPS site where the browser
   blocks it (CORS/private-network). Dashboard probed it on every load.
3. `WEBGL_debug_renderer_info` is deprecated in Firefox.

## 3. Changes (branch only)
- `scanReport.js`: primitive-only values (`primitiveValue`/`strOrNull`);
  device model from string fields only; canonical payloads sanitized on
  read (fields, insights, recommendations, confidence, device, unavailable).
- `i18n.jsx`: `t()`/`tb()` return '' for non-strings, never an object.
- `api.js`: local agent (8000) probed only when the page itself is served
  from localhost; public site throws typed `LocalAgentDisconnected`,
  Dashboard shows a clear disconnected note, site never crashes, no
  server-localhost substitution, CORS policy unchanged (no blanket allow;
  local agent still origin-allowlisted in app.py). Browser Scan and the
  explicit Full Scanner (127.0.0.1:8765, pairing token) are separate paths.
- `api.js`: dropped deprecated WebGL extension; standard `RENDERER` used
  (masked in Firefox — labelled as browser-reported, not invented).
- `HealthReport.jsx`: scan history & trend from local IndexedDB + CSV
  export (parity with local `/api/history`, `/api/history/trend`,
  `/api/export/csv`, without uploading anything).
- Regression tests for React #31 (analysis model object + poisoned
  canonical payload) in `tests/frontend_scan_report.test.mjs`.
- Rebuilt `frontend/dist` (new bundle `index-BdYP374p.js`).

## 4. Parity matrix (original local app vs web)
| Feature | Local | Web | Status |
|---|---|---|---|
| Dashboard cards/health | yes | yes, same canonical scan | parity |
| Full hardware scan | /api/scan | Full Scanner download+pairing | parity (manual launch) |
| Browser preliminary scan | n/a | yes, labelled | web-only |
| Security scan/quarantine | yes | local-agent only, labelled unavailable on public | partial (needs agent) |
| Health report/insights | yes | yes | parity |
| History/trend | /api/history | IndexedDB history+trend (this branch) | parity |
| Export JSON/CSV | yes | JSON + CSV (this branch) | parity |
| Export report.zip (charts) | yes | server export when raw analysis present | partial |
| Byte assistant | yes | yes, consent-gated scan attach | parity |
| Settings/About, AR/EN RTL | yes | yes | parity |
| Offline scan/report | yes | after page load, browser+saved reports | parity |
| Backup/restore | local | not in web UI | gap (owner decision) |

## 5. Architecture
Browser Scan (visitor APIs, measured/estimated/unavailable) · Full Scanner
(stdlib Python, temporary, 127.0.0.1:8765, single-use token, exits after
scan, no installs, nothing stored server-side) · Local agent (8000, only
when page served locally) · Cloud API (analysis/Byte/downloads only, never
server hardware). Temporary dependencies: none installed; scanner is
stdlib-only and self-terminating; cleanup = process exit, report kept only
in visitor IndexedDB.

## 6. Privacy isolation
Reports in IndexedDB under random local profile id; per-profile isolation
tested (second context sees nothing); upload only with explicit consent,
server `stored:false`; Byte scan attach opt-in per message, allowlisted
fields, no identifiers; no raw serials/hostnames/usernames collected.

## 7. Byte
Live on production (verified real reply 2026-12-19), model
gemini-3.5-flash-lite default, key server-side only, consent contract
above, errors distinguished (missing/invalid key, model, quota, network).

## 8. Health accuracy
Overall Health only from measured battery health + disk wear/SMART
(≥2 required, else null+explanation); RAM/free space = capacity,
temperature = operating condition; no paste/fan/silicon/SSD-life claims;
stable specs on cards, live load labelled separately; unknown never a
card value; CPU model shown when Full Scanner provides it.

## 9. Testing (actual)
- Python: 88 passed. Node: 22 passed (incl. 2 new regression tests).
- UI acceptance (headless Chrome, local backend = agent present): 20/20.
- Frontend build: OK. Production: health react, scanner download 200,
  Byte live reply. Without agent: public site loads, disconnected note,
  Browser Scan path (no 8000 probe after this branch; before it, the
  probe was the reported CORS error). With agent: local UI acceptance.
- Firefox: NOT available in this environment — not tested; fixes target
  the exact Firefox console errors reported. Owner Firefox retest needed
  after merge/deploy approval.
- Windows/macOS real devices: still untested. CI: GitHub Actions workflow
  push previously blocked by workflows permission; not claimed.

## 10. Remaining gaps / owner decisions
Merge+deploy PR #12 (owner approval) → Firefox retest; Windows/macOS
real-device scanner tests; CI permission; backup/restore web UI;
report.zip charts parity; security quarantine on public web (needs agent
by design).

## 11. Branch / PR
Branch `fix/production-runtime-audit`, PR #12, base main `a31cd3d`.
STOPPED before merge/deploy per instructions.

## 12. Production verification
Production = main `a31cd3d` bundle `index-CoUmh6AZ.js` (verified above);
fixes are NOT live until owner approves merge/deploy.

## 13. Permission-based local terminal diagnostics (added)
Audit first: scanner already binds 127.0.0.1 only, origin allowlist,
single-use pairing token, no uploads. Added `POST /diagnostic` to the
Full Scanner (local agent only, never cloud): website sends only a
diagnostic ID + explicit approval; fixed read-only allowlist per OS
(Linux lscpu/free/df/upower/lspci/uname; Windows PowerShell
Get-CimInstance/Get-PhysicalDisk; macOS sysctl/vm_stat/df/
system_profiler/sw_vers). Exact command shown in UI before execution;
approve checkbox, uncheck = revoke; shell=False, no chaining/arbitrary
commands, no admin, no personal files, 10s timeout, 32KB output cap,
minimal env, local log only (printed + in-memory), statuses
measured / unavailable / permission-denied, nothing to cloud/Byte
without separate consent. Tests: 6 diagnostic tests (denied without
approval, arbitrary command rejected, no shell metacharacters, cap,
timeout, real Linux measured, endpoint token+approval) — Python total
93 passed, UI 20/20, build OK. Windows/macOS commands are
written-but-unverified (simulated by registry tests only), Linux real.

## 14. Revoke fix + owner consent decision (PR #12 review follow-up)
Owner decision (explicit): consent is **All-or-Nothing** by design — the
visitor presses "Allow Device Diagnostics" and approves all eight
categories once, with categories, exact commands, and permissions shown
before approval. No per-category selection will be added; this is an
intentional owner decision, not a defect.

Revoke defect fixed in `scanner_downloads/full_scanner.py`:
- Every diagnostic/scan subprocess now runs via a tracked `Popen`
  (`_managed_run`, `shell=False`, own process group on POSIX /
  new process group on Windows) registered in an `OperationController`.
- Revoke (`POST /shutdown`, the website revoke path) flips the revoked
  flag first so no new operation can start or register, terminates the
  whole running process group (SIGTERM, escalating to SIGKILL after a
  2s grace), explicitly invalidates the pairing token/session
  (`PairingToken.revoke()` — verify/consume/shutdown all fail with
  "session revoked" afterwards), then stops the agent server.
- A diagnostic killed by revoke reports `permission-denied` /
  "stopped: permission was revoked", never a fake measurement.
- New tests: revoke kills a running 30s diagnostic immediately, kills
  the whole process group (child process included), token invalid +
  no new operations after revoke, and end-to-end `/shutdown` during a
  running diagnostic (403 revoked, server stops).
- Still NOT real-device tested: Windows, macOS, and Firefox. Linux is
  the only real-tested platform; Windows/macOS diagnostic commands and
  installers are registry/simulated only, and Firefox fixes target the
  reported console errors pending owner retest after merge approval.
- UI: install + permission flow now lives in a side drawer (panel on the
  inline-end side, RTL/LTR aware via `insetInlineEnd`) in Full Scan:
  installer downloads/steps, pairing token, all eight categories with
  exact commands, Allow/Reject, progress, and Revoke are inside the
  drawer. Consent remains All-or-Nothing per owner decision.
