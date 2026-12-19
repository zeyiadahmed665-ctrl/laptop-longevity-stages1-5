"""Final acceptance audit additions (branch audit/full-project-testing).

Covers scanner security edges + Windows/macOS parser fixtures with realistic
tool output and missing-tool/permission cases. Windows/macOS here are
SIMULATED parser fixtures only -- no real-device claim.
"""
import http.client, importlib.util, io, json, os, plistlib, threading
from contextlib import redirect_stdout, redirect_stderr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOOD = "https://laptop-longevity-stages1-5.vercel.app"


def _scanner():
    spec = importlib.util.spec_from_file_location(
        "full_scanner_audit", os.path.join(ROOT, "scanner_downloads", "full_scanner.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def _serve(mod):
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def _req(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, body=body, headers=headers or {})
    r = conn.getresponse(); data = r.read(); hdrs = dict(r.getheaders()); conn.close()
    return r.status, hdrs, data


def test_cors_preflight_only_for_allowed_origin():
    mod = _scanner(); srv, port = _serve(mod)
    try:
        st, h, _ = _req(port, "OPTIONS", "/scan", headers={
            "Origin": GOOD, "Access-Control-Request-Method": "POST"})
        assert st == 204 and h.get("Access-Control-Allow-Origin") == GOOD
        assert h.get("Access-Control-Allow-Private-Network") == "true"
        st, h, _ = _req(port, "OPTIONS", "/scan", headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "POST"})
        assert st == 403 and "Access-Control-Allow-Origin" not in h
        # Preflight must not consume the token.
        st, _, _ = _req(port, "POST", "/scan", body=b"{}", headers={
            "Origin": GOOD, "Content-Type": "application/json",
            "X-Pairing-Token": mod.TOKEN})
        assert st == 200
    finally:
        srv.shutdown()


def test_health_and_unknown_paths_leak_nothing():
    mod = _scanner(); srv, port = _serve(mod)
    try:
        st, _, data = _req(port, "GET", "/health", headers={"Origin": GOOD})
        health = json.loads(data)
        assert st == 200 and health["ok"] is True
        assert health["scanner"] == "laptop-longevity-full-scanner"
        # Version + capabilities only: no hardware data, no token.
        assert set(health) == {"ok", "scanner", "agent", "version",
                               "capabilities", "diagnostic_categories",
                               "pairing_required", "idle_timeout_seconds",
                                   "protocol_scheme", "auto_pair_pending"}
        assert mod.TOKEN.encode() not in data
        for path in ("/", "/scan", "/etc/passwd", "/health/../scan"):
            st, _, data = _req(port, "GET", path, headers={"Origin": GOOD})
            assert st == 404, path
            assert mod.TOKEN.encode() not in data
        # Evil Host on health (DNS rebinding) rejected.
        st, _, _ = _req(port, "GET", "/health",
                        headers={"Origin": GOOD, "Host": "evil.example.com"})
        assert st == 403
    finally:
        srv.shutdown()


def test_malformed_content_length_and_type_do_not_consume_token():
    mod = _scanner(); srv, port = _serve(mod)
    try:
        base = {"Origin": GOOD, "X-Pairing-Token": mod.TOKEN}
        st, _, _ = _req(port, "POST", "/scan", body=b"{}",
                        headers={**base, "Content-Type": "text/plain"})
        assert st == 415
        # Negative / non-numeric Content-Length via raw socket-level headers.
        for bad in ("-1", "abc", "99999999999999999999"):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.putrequest("POST", "/scan", skip_accept_encoding=True)
            conn.putheader("Origin", GOOD)
            conn.putheader("Content-Type", "application/json")
            conn.putheader("X-Pairing-Token", mod.TOKEN)
            conn.putheader("Content-Length", bad)
            conn.endheaders(b"{}")
            r = conn.getresponse(); r.read(); conn.close()
            assert r.status in (400, 413), (bad, r.status)
        st, _, _ = _req(port, "POST", "/scan", body=b"{}", headers={
            **base, "Content-Type": "application/json"})
        assert st == 200  # token survived every malformed attempt
    finally:
        srv.shutdown()


def test_scanner_binds_loopback_only_and_token_not_logged():
    src = open(os.path.join(ROOT, "scanner_downloads", "full_scanner.py")).read()
    assert 'ThreadingHTTPServer(("127.0.0.1", args.port), Handler)' in src
    assert '"0.0.0.0"' not in src
    mod = _scanner(); srv, port = _serve(mod)
    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            st, _, data = _req(port, "POST", "/scan", body=b"{}", headers={
                "Origin": GOOD, "Content-Type": "application/json",
                "X-Pairing-Token": mod.TOKEN})
        assert st == 200
        assert mod.TOKEN not in out.getvalue() + err.getvalue()
        assert mod.TOKEN.encode() not in data
    finally:
        srv.shutdown()


def test_report_has_no_identifiers_anywhere():
    d = _scanner().collect()
    blob = json.dumps(d).lower()
    for banned in ("hostname", "username", "serial", "uuid", "mac_address",
                   os.path.expanduser("~").lower()):
        assert banned not in blob, banned


# ── Windows fixtures (simulated CIM/PowerShell JSON, NOT a real device) ──

def _win_out():
    return {"cpu_model": None, "cpu_cores_logical": 8, "cpu_cores_physical": None,
            "gpus": [], "cpu_temp_c": None, "battery": None, "disk": None,
            "model": None, "ram_gb": None, "ram_modules": None,
            "ram_type": None, "ram_speed_mhz": None}


def test_windows_single_object_cim_and_virtual_gpu_filtered():
    mod = _scanner(); out, reasons = _win_out(), {}
    # PowerShell ConvertTo-Json emits a bare object (not array) for 1 item.
    d = {"cpu": {"Name": "AMD Ryzen 5 5600H", "NumberOfCores": 6,
                 "NumberOfLogicalProcessors": 12},
         "gpu": {"Name": "Microsoft Basic Display Adapter", "AdapterRAM": 0},
         "sys": {"Manufacturer": "HP", "Model": "Victus"},
         "ram": {"Capacity": 17179869184, "ConfiguredClockSpeed": 4800,
                 "SMBIOSMemoryType": 34},
         "disks": {"Id": "0", "Name": "SK hynix", "Media": "SSD", "Bus": "NVMe",
                   "Size": 512110190592, "Health": "Healthy", "Wear": None,
                   "POH": None, "Temp": None, "Err": 0},
         "smart": [], "thermal": [], "batinfo": {}, "bat": None}
    mod.windows_from_ps(d, out, reasons)
    assert out["cpu_cores_physical"] == 6 and out["ram_type"] == "DDR5"
    assert out["gpus"] == [] and "GPU" in reasons
    assert out["battery"] is None and "battery health" in reasons
    assert "CPU temperature" in reasons
    assert "disk SMART/wear" in reasons  # counters empty -> reason, not invented


def test_windows_missing_everything_unavailable_with_reasons():
    mod = _scanner(); out, reasons = _win_out(), {}
    mod.windows_from_ps({}, out, reasons)
    for key in ("GPU", "disk SMART/wear", "CPU temperature", "battery health"):
        assert reasons.get(key), key
    assert out["cpu_model"] is None and out["disk"] is None


def test_windows_battery_desktop_no_battery():
    mod = _scanner(); out, reasons = _win_out(), {}
    mod.windows_from_ps({"batinfo": {}, "bat": None}, out, reasons)
    assert out["battery"] is None
    assert "unavailable" in reasons["battery health"]


# ── macOS fixtures (simulated tool output, NOT a real device) ──

def _mac_fixture_run(cmd, timeout=15):
    joined = " ".join(cmd)
    if "brand_string" in joined:
        return "Apple M1"
    if "physicalcpu" in joined:
        return "8"
    if "system_profiler" in joined:
        return json.dumps({
            "SPHardwareDataType": [{"chip_type": "Apple M1",
                                    "machine_name": "MacBook Air",
                                    "serial_number": "SECRET-SERIAL"}],
            "SPDisplaysDataType": [{"sppci_model": "Apple M1",
                                    "spdisplays_vram_shared": "16 GB"}]})
    if "diskutil" in joined:
        return plistlib.dumps({"MediaName": "APPLE SSD AP0256",
                               "SolidState": True, "BusProtocol": "PCI-Express",
                               "SMARTStatus": "Verified",
                               "TotalSize": 251000193024}).decode()
    if "ioreg" in joined:
        return plistlib.dumps([{"DesignCapacity": 4382,
                                "AppleRawMaxCapacity": 3900,
                                "CurrentCapacity": 1950, "CycleCount": 210,
                                "IsCharging": False}]).decode()
    return ""


def test_macos_collect_from_fixtures_no_serial():
    mod = _scanner()
    out = {"cpu_model": None, "cpu_cores_physical": None, "gpus": [],
           "disk": None, "battery": None, "model": None}
    reasons = {}
    orig_run, orig_smart = mod.run, mod.smartctl_best
    mod.run = _mac_fixture_run
    mod.smartctl_best = lambda hint="", device=None: ({}, "smartmontools not installed")
    try:
        mod.collect_mac(out, reasons)
    finally:
        mod.run, mod.smartctl_best = orig_run, orig_smart
    assert out["cpu_model"] == "Apple M1" and out["cpu_cores_physical"] == 8
    assert out["gpus"][0]["name"] == "Apple M1"
    assert out["disk"]["type"] == "nvme" and out["disk"]["smart_ok"] is True
    assert out["battery"]["health_percent"] == round(3900 / 4382 * 100, 1)
    assert "CPU temperature" in reasons
    assert "SECRET-SERIAL" not in json.dumps(out)


def test_macos_missing_tools_unavailable_with_reasons():
    mod = _scanner()
    out = {"cpu_model": None, "cpu_cores_physical": None, "gpus": [],
           "disk": None, "battery": None, "model": None}
    reasons = {}
    orig_run, orig_smart = mod.run, mod.smartctl_best
    mod.run = lambda cmd, timeout=15: ""
    mod.smartctl_best = lambda hint="", device=None: ({}, "smartmontools not installed")
    try:
        mod.collect_mac(out, reasons)
    finally:
        mod.run, mod.smartctl_best = orig_run, orig_smart
    assert out["battery"] is None and "battery health" in reasons
    assert "GPU" in reasons and "disk SMART/wear" in reasons
    assert "CPU temperature" in reasons


def test_macos_ioreg_malformed_and_desktop():
    mod = _scanner()
    assert mod.parse_ioreg_battery("not a plist") is None
    assert mod.parse_ioreg_battery(plistlib.dumps([]).decode()) is None
    # Apple Silicon percentage MaxCapacity must not become fake health.
    xml = plistlib.dumps([{"DesignCapacity": 4382, "MaxCapacity": 92,
                           "CurrentCapacity": 46}]).decode()
    assert mod.parse_ioreg_battery(xml) is None
