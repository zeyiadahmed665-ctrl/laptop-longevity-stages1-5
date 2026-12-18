# Laptop Longevity — Public Platform

Anyone opening the public link scans **their own device**, never the
server's hardware. Same UI on Windows, Linux, and macOS.

## Flow
1. **Preliminary browser scan** (immediate): browser-supported APIs only.
   Every value is labelled `measured` / `estimated` / `unavailable`.
   RAM is estimated (browser-capped at 8 GB), storage is the browser
   quota (not disk size), battery is charge-only. Battery health, disk
   SMART/wear, CPU model and CPU temperature are **unavailable** in a
   browser and are never invented. It is never presented as a full
   hardware scan.
2. **Local Full Scanner** (download, launch manually): a stdlib-only
   Python script (logic ported from `collectors.py`) binds `127.0.0.1`
   only, prints a single-use pairing token (10-minute expiry), and
   answers one `/scan` endpoint after Host/Origin/token validation.
   It reads CPU model/cores, RAM, GPU, storage, battery charge/health,
   disk SMART/wear and temperatures **when the OS, tools, and
   permissions allow**; anything else is `unavailable` with a reason.
   No personal files, passwords, keys, serials, hostnames, or usernames.
3. **Local reports & privacy**: reports are saved in the visitor's
   browser (IndexedDB) under a random local device-profile id (not a
   hardware identifier). They survive reopening the site, stay separated
   per device/profile, and are **not uploaded by default**. Uploading
   for server insights is a separate explicit-consent step; the server
   validates/sanitizes and does **not store** the report (`stored:false`).
4. **Health analysis & Byte**: insights/recommendations come from
   measured values only (bilingual AR/EN). Byte receives the visitor's
   latest locally-saved report as context and must not invent beyond it.

## Per-OS scanner coverage
- **Linux** (tested end-to-end): CPU model/physical cores (`/proc/cpuinfo`),
  RAM, GPU (`lspci`/`nvidia-smi`), battery charge/health/cycles (sysfs),
  disk model/type/size, SMART/wear via `smartctl` when smartmontools is
  installed (may need sudo), CPU temperature via hwmon/thermal zones.
- **Windows** (written, **not tested on a real machine**): PowerShell CIM
  for CPU/GPU/RAM modules/disk reliability (wear, power-on hours, temp),
  SMART failure prediction, thermal zone, battery health via
  BatteryStaticData/BatteryFullChargedCapacity. Needs Python 3.
- **macOS** (written, **not tested on a real machine**): `sysctl`,
  `system_profiler`, `ioreg` battery health/cycles, `diskutil` SMART
  status; wear needs smartmontools; CPU temperature unavailable.

## Offline limits (after the page has loaded)
- Works offline: preliminary browser scan (local labelled values),
  connecting to the local Full Scanner, saving/reopening/deleting
  local reports.
- Needs internet: server analysis/insights upload, Byte (Gemini),
  downloading the scanner in the first place.

## Security
Single-use expiring pairing token, validated **before** consumption
(malformed/oversized requests never burn it), atomic consumption under
concurrency, proper Host parsing (DNS-rebinding), Origin allowlist
(CSRF), JSON-only, body size caps, allowlisted download names, report
validation/sanitization, no identifiers accepted or echoed.
