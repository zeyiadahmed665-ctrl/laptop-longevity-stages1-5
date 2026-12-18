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
        assert _post(port)[0] == 401                                   # no token
        assert _post(port, token="wrong")[0] == 401                    # bad token
        assert _post(port, token=mod.TOKEN, origin="https://evil.example.com")[0] == 403
        assert _post(port, token=mod.TOKEN, host="evil.example.com")[0] == 403  # DNS rebinding
        assert _post(port, token=mod.TOKEN, path="/etc/passwd")[0] == 404       # no arbitrary endpoints
        code, d = _post(port, token=mod.TOKEN,
                        origin="https://laptop-longevity-stages1-5.vercel.app")
        assert code == 200 and d["scanner"] == "laptop-longevity-full-scanner"
    finally:
        srv.shutdown()
