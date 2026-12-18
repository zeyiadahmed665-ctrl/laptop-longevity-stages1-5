# Final Acceptance Audit — audit/full-project-testing

Date: 2026-12-18. No new features. One small UI hardening: Byte consent
checkbox is disabled while a reply is in flight (no mid-flight toggling).
`main` unchanged at `b5fe407`; no merge/deploy/rebase/force-push.

## Results
- Python: **74 passed** (63 before + 11 new in `tests/test_acceptance_audit.py`)
- Node: **11 passed** (Byte privacy + local reports)
- Real UI (headless Chrome via CDP, `tests/ui_acceptance.mjs`): **18/18 passed**
  - Dashboard, Full Scan (Quick/Preliminary), Health Report, Byte, Settings,
    About all render; AR=rtl/ar, EN=ltr/en
  - Saved report restored after reload; second browser context (second
    device) does not see the first device's report
  - Byte consent: off = context null; on = sanitized report attached
    (no SECRET identifiers); resets after success AND failure; next message
    sends nothing without fresh consent; checkbox disabled+reset while
    awaiting reply. Verified from actual intercepted request bodies.
- Frontend build OK (JS 313.63 kB, CSS 24.98 kB)

## Full Scanner v2 security (all passing)
Invalid/oversized/malformed-JSON/wrong-content-type/malformed
Content-Length do not consume token; expired/reused/concurrent
(exactly one of 8 wins); Host allowlist + proper parsing (DNS rebinding);
Origin required + allowlist (CSRF, spoofed origins rejected); CORS
preflight only for allowed origin incl. Private-Network header; binds
127.0.0.1 only (source-checked, no 0.0.0.0); token never in logs or
responses; reports contain no hostname/username/serial/UUID/home path.

## Windows/macOS — simulation only, NOT real devices
Parser fixtures: Windows single-object CIM JSON, virtual GPU filtered,
empty counters -> unavailable+reason, desktop no-battery; macOS
system_profiler/diskutil/ioreg fixtures (serial never copied), missing
tools -> unavailable+reason, malformed ioreg, Apple Silicon percentage
MaxCapacity not turned into fake health. Real Windows/macOS machines
remain untested; visitor needs Python 3.

## Live services
- Byte on Vercel: `POST /api/byte/chat` -> 503 "Byte is not configured
  yet" — `GEMINI_API_KEY` still absent; live Gemini untested.
- CI: workflow file exists locally only; push returns GitHub 403
  (integration lacks `workflows` permission). No Actions run exists;
  CI success is NOT claimed. Fix: add `.github/workflows/tests.yml`
  via GitHub UI or grant workflows permission.

## Remaining defects / blockers (severity)
1. High: Byte dead on public site until زياد adds GEMINI_API_KEY in Vercel.
2. High: Windows/macOS scanner unverified on real hardware.
3. Medium: No CI (workflows permission); test results are local-only.
4. Medium: Branch diverged from main (catch-up merge plan stands);
   merge/deploy await زياد approval.
5. Low: SMART/wear needs smartmontools/admin on some systems;
   CPU temp unavailable on macOS and many Windows machines (labelled).
