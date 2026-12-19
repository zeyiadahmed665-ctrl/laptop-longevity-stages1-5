import importlib.util, subprocess
spec = importlib.util.spec_from_file_location("fs", "scanner_downloads/full_scanner.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def test_denied_without_approval():
    assert m.run_diagnostic("os", False)["status"] == "permission-denied"
    assert m.run_diagnostic("os", "yes")["status"] == "permission-denied"

def test_arbitrary_command_rejected():
    assert m.run_diagnostic("rm -rf /", True)["status"] == "unavailable"
    assert m.run_diagnostic("cpu; rm -rf /", True)["status"] == "unavailable"

def test_allowlist_no_shell_metachars():
    for os_cmds in m.DIAGNOSTICS.values():
        for argv in os_cmds.values():
            assert isinstance(argv, list)
            assert not any(c in " ".join(argv) for c in [";", "&&", "||", "`", "$("])

def test_output_capped_and_timeout():
    class R: returncode = 0; stdout = "x" * 100000; stderr = ""
    r = m.run_diagnostic("os", True, runner=lambda *a, **k: R())
    assert r["status"] == "measured" and len(r["output"]) == 32768
    def boom(*a, **k): raise subprocess.TimeoutExpired("x", 10)
    assert m.run_diagnostic("os", True, runner=boom)["status"] == "unavailable"

def test_real_linux_diagnostic():
    if m._os_key() == "linux":
        assert m.run_diagnostic("os", True)["status"] == "measured"

def test_diagnostic_endpoint_requires_token_and_approval():
    import json, threading, urllib.request, urllib.error
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/diagnostic"
    def post(body, token):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
            "Content-Type": "application/json", "X-Pairing-Token": token,
            "Origin": "https://laptop-longevity-stages1-5.vercel.app"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r: return r.status, json.load(r)
        except urllib.error.HTTPError as e: return e.code, json.load(e)
    try:
        assert post({"id": "os", "approved": True}, "wrong")[0] == 401
        code, body = post({"id": "os", "approved": False}, m.TOKEN)
        assert code == 403 and body["status"] == "permission-denied"
        code, body = post({"id": "evil", "approved": True}, m.TOKEN)
        assert body["status"] == "unavailable"
        if m._os_key() == "linux":
            code, body = post({"id": "os", "approved": True}, m.TOKEN)
            assert code == 200 and body["status"] == "measured"
    finally:
        srv.shutdown()
