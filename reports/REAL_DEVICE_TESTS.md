# Real-device test checklist — Windows & macOS Full Scanner

Status: **not yet run on real Windows/macOS hardware.** Linux is verified
end-to-end. Fixtures/mocks are not a substitute. A tester with a real machine
runs this and reports pass/fail per line; do not mark support verified until
every required line passes on that OS.

## Prerequisites (both OS)
- Python 3.8+ installed (`py -3 --version` on Windows, `python3 --version` on macOS).
- Download from the website Full Scan page: `full_scanner.py` + launcher
  (`full-scanner-windows.bat` / `full-scanner-macos.command`) into one folder.

## Step 0 — self-diagnostic (no website needed)
```
Windows:  py -3 full_scanner.py --self-test
macOS:    python3 full_scanner.py --self-test
```
Check: prints JSON + "no server started, nothing uploaded"; `os` matches the
machine; CPU model/cores and RAM are real; every missing value appears in
`unavailable` with a reason in `unavailable_reasons`; no hostname, username,
serial number, or UUID anywhere in the output.

## Windows checks
- [ ] Double-click `full-scanner-windows.bat` → token printed, single-use/10-min notice.
- [ ] Without Python 3: clear message + python.org link + "Nothing was scanned".
- [ ] CPU model/cores, RAM total (+modules/type/speed if shown) match Task Manager.
- [ ] GPU name matches Device Manager; virtual adapters not listed as real GPU.
- [ ] Storage total/free matches Explorer; disk type (SSD/NVMe/HDD) correct.
- [ ] Battery laptop: charge % matches Windows; health % plausible vs
      `powercfg /batteryreport` (full-charge / design capacity).
- [ ] Desktop/no battery: battery unavailable with reason, no invented value.
- [ ] SMART/wear: value shown only if counters available, else unavailable+reason.
- [ ] Website flow: paste token → consent tick → Connect & Run Full Scanner v2
      → report shows THIS machine; token reuse rejected; report saved locally,
      visible after closing/reopening the site; nothing uploaded without consent.

## macOS checks
- [ ] Double-click `full-scanner-macos.command` (right-click → Open first time
      if Gatekeeper warns) → token printed.
- [ ] CPU model/cores, RAM match  Apple menu → About This Mac.
- [ ] GPU matches System Information → Graphics/Displays.
- [ ] Storage total/free matches Finder; SMART status shown or unavailable+reason.
- [ ] MacBook battery: charge % matches menu bar; health/cycles plausible vs
      System Information → Power; no fake health from MaxCapacity ratio.
- [ ] CPU temperature unavailable with reason (expected on macOS).
- [ ] Website flow: same as Windows (token, consent, local save, reopen, reuse rejected).

## Report back
OS + version, machine model, Python version, each checkbox pass/fail, and the
`--self-test` JSON with any identifiers removed (there should be none).
