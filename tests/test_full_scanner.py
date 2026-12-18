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
    for name in ("full_scanner.py", "full-scanner-linux.sh", "full-scanner-windows.bat"):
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
    assert any("70%" in i for i in d["insights"])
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
    for item in ("GPU", "disk SMART/wear", "CPU temperature", "battery health"):
        assert item in d["unavailable"]


def test_scanner_collect_unavailable_labels():
    d = _scanner().collect()
    for item in ("GPU", "disk SMART/wear", "CPU model", "CPU temperature"):
        assert item in d["unavailable"]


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
