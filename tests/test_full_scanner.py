import importlib.util, os, threading, urllib.request, urllib.error, json
from fastapi.testclient import TestClient
import app as appmod

c = TestClient(appmod.app, base_url="http://127.0.0.1:8000")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scanner():
    spec = importlib.util.spec_from_file_location(
        "full_scanner", os.path.join(ROOT, "scanner_downloads", "full_scanner.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def test_downloads_served_and_unknown_404():
    for name in ("full_scanner.py", "full-scanner-linux.sh", "full-scanner-windows.bat",
                 "full-scanner-macos.command"):
        r = c.get(f"/download/{name}")
        assert r.status_code == 200 and len(r.content) > 100
    assert c.get("/download/evil.py").status_code == 404
    assert c.get("/download/..%2fapp.py").status_code in (404, 400)


def test_browser_scan_labels_estimates_and_unavailable():
    r = c.post("/api/browser-scan", json={"cores": 8, "memory_gb": 8, "battery_percent": 90,
                                          "storage_quota_gb": 120})
    assert r.status_code == 200
    d = r.json()
    assert d["mode"] == "browser" and "estimated" in d["source_labels"]["ram_gb"]
    assert "battery health" in d["unavailable"]
    kinds = {f["key"]: f["kind"] for f in d["fields"]}
    assert kinds["cores"] == "measured" and kinds["ram_gb"] == "estimated"
    assert kinds["battery_health_percent"] == "unavailable"
    assert kinds["cpu_temperature"] == "unavailable"
    assert kinds["disk_smart_wear"] == "unavailable"


def test_full_scan_report_requires_consent_and_sanitizes():
    rep = {"scanner": "laptop-longevity-full-scanner", "os": "Linux", "arch": "x86_64",
           "cpu_cores_logical": 8, "ram_gb": 16, "storage_total_gb": 512,
           "storage_free_gb": 100, "battery": {"charge_percent": 100, "health_percent": 24.2},
           "hostname": "SECRET-PC", "username": "someone"}
    assert c.post("/api/full-scan-report", json={"report": rep}).status_code == 400
    r = c.post("/api/full-scan-report", json={"consent": True, "report": rep})
    assert r.status_code == 200
    d = r.json()
    assert d["stored"] is False and d["report"]["battery_health_percent"] == 24.2
    assert "SECRET-PC" not in json.dumps(d) and "someone" not in json.dumps(d)
    assert any("70%" in i["en"] and "70%" in i["ar"] for i in d["insights"])
    assert c.post("/api/full-scan-report", json={"consent": True, "report": {"scanner": "x"}}).status_code == 400


def test_scanner_collect_shape_no_identifiers():
    d = _scanner().collect()
    assert d["scanner"] == "laptop-longevity-full-scanner"
    assert d["cpu_cores_logical"] >= 1
    for banned in ("hostname", "username", "serial", "mac"):
        assert banned not in d


def _serve(mod):
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def _post(port, token=None, origin=None, host=None, path="/scan"):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json"})
    if token: req.add_header("X-Pairing-Token", token)
    if origin: req.add_header("Origin", origin)
    if host: req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {}


def test_scanner_token_host_origin_guards():
    mod = _scanner(); srv, port = _serve(mod)
    try:
        assert _post(port)[0] == 403                                   # no origin (CSRF guard)
        assert _post(port, origin="https://laptop-longevity-stages1-5.vercel.app")[0] == 401  # no token
        assert _post(port, token="wrong", origin="https://laptop-longevity-stages1-5.vercel.app")[0] == 401  # bad token
        assert _post(port, token=mod.TOKEN, origin="https://evil.example.com")[0] == 403
        assert _post(port, token=mod.TOKEN, host="evil.example.com")[0] == 403  # DNS rebinding
        assert _post(port, token=mod.TOKEN, origin="https://laptop-longevity-stages1-5.vercel.app", path="/etc/passwd")[0] == 404       # no arbitrary endpoints
        code, d = _post(port, token=mod.TOKEN,
                        origin="https://laptop-longevity-stages1-5.vercel.app")
        assert code == 200 and d["scanner"] == "laptop-longevity-full-scanner"
    finally:
        srv.shutdown()


GOOD_ORIGIN = "https://laptop-longevity-stages1-5.vercel.app"


def test_token_single_use_reuse_rejected():
    mod = _scanner(); srv, port = _serve(mod)
    try:
        assert _post(port, token=mod.TOKEN, origin=GOOD_ORIGIN)[0] == 200
        code, d = _post(port, token=mod.TOKEN, origin=GOOD_ORIGIN)  # reuse
        assert code == 401
    finally:
        srv.shutdown()


def test_wrong_token_does_not_consume_real_token():
    mod = _scanner(); srv, port = _serve(mod)
    try:
        assert _post(port, token="wrong", origin=GOOD_ORIGIN)[0] == 401
        assert _post(port, token=mod.TOKEN, origin=GOOD_ORIGIN)[0] == 200
    finally:
        srv.shutdown()


def test_expired_token_rejected():
    mod = _scanner()
    now = [1000.0]
    mod.PAIRING = mod.PairingToken(ttl=60, clock=lambda: now[0])
    srv, port = _serve(mod)
    try:
        now[0] += 61  # past expiry
        assert _post(port, token=mod.PAIRING.value, origin=GOOD_ORIGIN)[0] == 401
    finally:
        srv.shutdown()


def test_concurrent_requests_exactly_one_wins():
    mod = _scanner(); srv, port = _serve(mod)
    results = []
    def hit():
        results.append(_post(port, token=mod.TOKEN, origin=GOOD_ORIGIN)[0])
    try:
        threads = [threading.Thread(target=hit) for _ in range(8)]
        for t in threads: t.start()
        for t in threads: t.join()
        assert results.count(200) == 1 and results.count(401) == 7
    finally:
        srv.shutdown()


def test_host_origin_csrf_disallowed_cases():
    mod = _scanner(); srv, port = _serve(mod)
    try:
        # Missing Origin on POST (CSRF/simple-form style) is rejected.
        assert _post(port, token=mod.TOKEN)[0] == 403
        for bad_origin in ("https://evil.example.com",
                           "http://laptop-longevity-stages1-5.vercel.app",  # not https
                           "https://laptop-longevity-stages1-5.vercel.app.evil.com",
                           "https://sub.laptop-longevity-stages1-5.vercel.app",
                           "null"):
            assert _post(port, token=mod.TOKEN, origin=bad_origin)[0] == 403, bad_origin
        for bad_host in ("evil.example.com", "localhost.evil.com",
                         "127.0.0.1.evil.com", "evil.com:8765"):
            assert _post(port, token=mod.TOKEN, origin=GOOD_ORIGIN, host=bad_host)[0] == 403, bad_host
        # None of the rejected attempts consumed the token.
        assert _post(port, token=mod.TOKEN, origin=GOOD_ORIGIN)[0] == 200
    finally:
        srv.shutdown()


def test_consent_upload_invalid_data_and_not_stored():
    base = {"scanner": "laptop-longevity-full-scanner", "os": "Linux", "arch": "x86_64",
            "cpu_cores_logical": 8, "ram_gb": 16, "storage_total_gb": 512,
            "storage_free_gb": 100, "battery": None}
    # Consent must be explicit boolean true.
    for payload in ({"report": base}, {"consent": False, "report": base},
                    {"consent": "true", "report": base}, {"consent": 1, "report": base}):
        assert c.post("/api/full-scan-report", json=payload).status_code == 400
    # Invalid data rejected, not silently cleaned.
    for bad in ({**base, "ram_gb": "16"}, {**base, "ram_gb": 99999},
                {**base, "cpu_cores_logical": True}, {**base, "os": 123},
                {**base, "battery": {"health_percent": 999}},
                {**base, "battery": "yes"}, {"scanner": "other"}):
        assert c.post("/api/full-scan-report",
                      json={"consent": True, "report": bad}).status_code == 400, bad
    r = c.post("/api/full-scan-report", json={"consent": True, "report": base})
    assert r.status_code == 200
    d = r.json()
    assert d["stored"] is False  # processed in-memory only, never persisted
    # Unavailable is derived from measured values: this report has no CPU
    # model/temp, GPU, SMART or battery health, so all are listed.
    for item in ("CPU model", "GPU", "disk SMART/wear", "CPU temperature", "battery health"):
        assert item in d["unavailable"]


def test_scanner_collect_unavailable_labels():
    d = _scanner().collect()
    # Measured on this Linux VM: CPU model/cores/RAM/storage. Whatever could
    # not be read must be labelled unavailable WITH a reason, never invented.
    assert d["cpu_model"] and "cpu_model" in d["measured"]
    assert "CPU model" not in d["unavailable"]
    for item in d["unavailable"]:
        assert d["unavailable_reasons"][item]
    for banned in ("hostname", "username", "serial", "uuid", "mac_address"):
        assert banned not in json.dumps(d).lower()


def test_windows_launcher_missing_python_message():
    bat = open(os.path.join(ROOT, "scanner_downloads", "full-scanner-windows.bat")).read()
    assert "Python 3 was not found" in bat and "python.org" in bat
    assert "Add python.exe to PATH" in bat


def _post_raw(port, body, token=None, origin=GOOD_ORIGIN, extra=None):
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "application/json", "Origin": origin}
    if token: headers["X-Pairing-Token"] = token
    if extra: headers.update(extra)
    conn.request("POST", "/scan", body=body, headers=headers)
    r = conn.getresponse(); r.read(); conn.close()
    return r.status


def test_invalid_request_does_not_consume_token():
    mod = _scanner(); srv, port = _serve(mod)
    try:
        # Oversized body with the VALID token must not burn it.
        assert _post_raw(port, b"x" * 5000, token=mod.TOKEN) == 413
        # Malformed JSON with the valid token must not burn it.
        assert _post_raw(port, b"{not json", token=mod.TOKEN) == 400
        # Token still works exactly once afterwards.
        assert _post(port, token=mod.TOKEN, origin=GOOD_ORIGIN)[0] == 200
        assert _post(port, token=mod.TOKEN, origin=GOOD_ORIGIN)[0] == 401
    finally:
        srv.shutdown()


def test_malformed_host_and_invalid_port_rejected():
    mod = _scanner()
    for bad in ("", None, "localhost:abc", "localhost:0", "localhost:99999",
                "localhost:", "localhost:8765:1", "[::1", "[::1]x",
                "[::1]:abc", "user@localhost", "localhost/path",
                " localhost", "127.0.0.1:8765 ", "::1", "localhost:-1"):
        assert mod.valid_host(bad) is False, bad
    for good in ("localhost", "localhost:8765", "127.0.0.1", "127.0.0.1:8765",
                 "[::1]", "[::1]:8765"):
        assert mod.valid_host(good) is True, good
    srv, port = _serve(mod)
    try:
        for bad_host in ("localhost:abc", "localhost:99999", "localhost:"):
            assert _post(port, token=mod.TOKEN, origin=GOOD_ORIGIN, host=bad_host)[0] == 403, bad_host
        # Rejected Host attempts did not consume the token.
        assert _post(port, token=mod.TOKEN, origin=GOOD_ORIGIN)[0] == 200
    finally:
        srv.shutdown()


def test_smartctl_parser_nvme_and_sata():
    mod = _scanner()
    nvme = mod.parse_smartctl_json({
        "model_name": "Samsung SSD 970", "device": {"type": "nvme"},
        "user_capacity": {"bytes": 500107862016},
        "smart_status": {"passed": True},
        "nvme_smart_health_information_log": {
            "percentage_used": 23, "data_units_written": 1000000,
            "power_on_hours": 5000, "temperature": 41, "media_errors": 0}})
    assert nvme["type"] == "nvme" and nvme["wear_percent"] == 23
    assert nvme["smart_ok"] is True and nvme["temp_c"] == 41
    sata = mod.parse_smartctl_json({
        "model_name": "WDC HDD", "rotation_rate": 5400,
        "smart_status": {"passed": False},
        "ata_smart_attributes": {"table": [
            {"id": 5, "name": "Reallocated_Sector_Ct", "raw": {"value": 12}}]}})
    assert sata["type"] == "hdd" and sata["smart_ok"] is False and sata["errors"] == 12


def test_windows_mapping_no_identifiers():
    mod = _scanner()
    out = {"cpu_cores_logical": 8, "cpu_cores_physical": None, "gpus": [],
           "cpu_temp_c": None, "battery": None, "disk": None, "model": None,
           "ram_gb": None, "ram_modules": None, "ram_type": None, "ram_speed_mhz": None}
    reasons = {}
    d = {"cpu": {"Name": "Intel(R) Core(TM) i5-1135G7", "NumberOfCores": 4,
                 "NumberOfLogicalProcessors": 8},
         "gpu": [{"Name": "Intel Iris Xe", "AdapterRAM": 1073741824}],
         "sys": {"Manufacturer": "Dell", "Model": "Vostro 15"},
         "uuid": "SECRET-UUID", "os": "Windows 11",
         "ram": [{"Capacity": 8589934592, "ConfiguredClockSpeed": 3200, "SMBIOSMemoryType": 26}],
         "sysdisk": 0,
         "disks": [{"Id": "0", "Name": "NVMe SSD", "Media": "SSD", "Bus": "NVMe",
                    "Size": 512110190592, "Health": "Healthy", "Wear": 10,
                    "POH": 3000, "Temp": 38, "Err": 0}],
         "smart": [{"PredictFailure": False, "Reason": 0}],
         "thermal": [{"CurrentTemperature": 3232}],
         "batinfo": {"EstimatedChargeRemaining": 100, "BatteryStatus": 2},
         "bat": {"design": 40590, "full": 9832, "cycles": 412}}
    mod.windows_from_ps(d, out, reasons)
    assert out["cpu_model"].startswith("Intel") and out["cpu_cores_physical"] == 4
    assert out["ram_gb"] == 8.0 and out["ram_type"] == "DDR4"
    assert out["disk"]["wear_percent"] == 10 and out["disk"]["smart_ok"] is True
    assert out["cpu_temp_c"] == 50.1
    assert out["battery"]["health_percent"] == 24.2 and out["battery"]["cycles"] == 412
    assert "SECRET-UUID" not in json.dumps(out)


def test_macos_ioreg_battery_parser():
    import plistlib
    mod = _scanner()
    xml = plistlib.dumps([{"DesignCapacity": 6000, "AppleRawMaxCapacity": 5100,
                           "CurrentCapacity": 2550, "CycleCount": 300,
                           "IsCharging": True}]).decode()
    bat = mod.parse_ioreg_battery(xml)
    assert bat["health_percent"] == 85.0 and bat["charge_percent"] == 50.0
    assert bat["cycles"] == 300
    assert mod.parse_ioreg_battery("") is None


def test_full_scan_report_new_fields_validated_and_sanitized():
    rep = {"scanner": "laptop-longevity-full-scanner", "os": "Windows", "arch": "AMD64",
           "model": "Dell Vostro", "cpu_model": "Intel i5", "cpu_cores_logical": 8,
           "cpu_cores_physical": 4, "cpu_temp_c": 95, "ram_gb": 8, "ram_type": "DDR4",
           "gpus": [{"name": "MX350", "vram_gb": 2, "temp_c": 60}],
           "storage_total_gb": 512, "storage_free_gb": 20,
           "disk": {"name": "NVMe", "type": "nvme", "wear_percent": 85,
                    "smart_ok": False, "hostname": "SECRET"},
           "battery": {"charge_percent": 100, "health_percent": 24.2, "cycles": 412},
           "unavailable_reasons": {}, "serial": "SECRET-SERIAL"}
    r = c.post("/api/full-scan-report", json={"consent": True, "report": rep})
    assert r.status_code == 200
    d = r.json()
    assert d["stored"] is False and d["report"]["cpu_model"] == "Intel i5"
    assert d["report"]["disk"]["wear_percent"] == 85
    assert "SECRET" not in json.dumps(d)
    assert d["unavailable"] == []  # everything measured in this report
    assert any("SMART" in i["en"] for i in d["insights"])
    assert d["recommendations"] and all("ar" in x and "en" in x for x in d["recommendations"])
    for bad in ({**rep, "cpu_temp_c": 999}, {**rep, "gpus": "MX350"},
                {**rep, "disk": {"smart_ok": "yes"}}, {**rep, "cpu_model": 5}):
        assert c.post("/api/full-scan-report",
                      json={"consent": True, "report": bad}).status_code == 400, bad


def test_self_test_mode_no_server():
    import subprocess, sys
    out = subprocess.run([sys.executable, os.path.join(ROOT, "scanner_downloads", "full_scanner.py"),
                          "--self-test"], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0
    assert "no server started, nothing uploaded" in out.stdout
    report = json.loads(out.stdout[:out.stdout.rindex("}") + 1])
    assert report["scanner"] == "laptop-longevity-full-scanner"
    assert "unavailable" in report and "unavailable_reasons" in report
    for banned in ("hostname", "username", "serial", "uuid"):
        assert banned not in json.dumps(report).lower()
