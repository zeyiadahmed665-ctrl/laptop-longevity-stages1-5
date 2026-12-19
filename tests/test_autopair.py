"""One-click direct: protocol launch + auto-pair, single installers."""
import base64, json, os, re, sys, threading, urllib.request, urllib.error
sys.path.insert(0, "scanner_downloads")
import full_scanner as m
from http.server import ThreadingHTTPServer

NONCE = "test-nonce-1234567890abcd"
ORIGIN = "https://laptop-longevity-stages1-5.vercel.app"


def _server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _post(base, path, body, origin=ORIGIN, headers=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    if origin:
        h["Origin"] = origin
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                 headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_parse_protocol_url():
    assert m.parse_protocol_url(f"laptop-longevity://start?nonce={NONCE}") == NONCE
    assert m.parse_protocol_url("https://evil.example/start?nonce=" + NONCE) is None
    assert m.parse_protocol_url("laptop-longevity://start?nonce=short") is None
    assert m.parse_protocol_url("laptop-longevity://other?nonce=" + NONCE) is None
    assert m.parse_protocol_url("") is None


def test_autopair_single_use_wrong_nonce_does_not_burn():
    ap = m.AutoPair()
    assert ap.register(NONCE)
    ok, _ = ap.claim("wrong-nonce-1234567890")
    assert not ok and ap.pending
    ok, _ = ap.claim(NONCE)
    assert ok and not ap.pending
    ok, _ = ap.claim(NONCE)  # replay
    assert not ok


def test_pair_endpoint_allowed_origin_only_and_token_works():
    m.AUTO_PAIR.register(NONCE)
    srv, base = _server()
    try:
        code, _ = _post(base, "/pair", {"nonce": NONCE},
                        origin="https://evil.example")
        assert code == 403
        code, data = _post(base, "/pair", {"nonce": NONCE})
        assert code == 200 and data["token"] == m.TOKEN
        code, _ = _post(base, "/pair", {"nonce": NONCE})  # single use
        assert code == 409
        # Paired token authorizes diagnostics (verify, not consumed).
        code, data = _post(base, "/diagnostic",
                           {"id": "cpu", "approved": True},
                           headers={"X-Pairing-Token": m.TOKEN})
        assert code == 200 and data["status"] in ("measured", "unavailable")
    finally:
        srv.shutdown(); srv.server_close()


def test_register_nonce_local_forward_only():
    srv, base = _server()
    try:
        code, _ = _post(base, "/register-nonce", {"nonce": NONCE}, origin=None)
        assert code == 403  # missing local-forward header
        code, _ = _post(base, "/register-nonce", {"nonce": NONCE},
                        headers={"X-Local-Forward": "1"})
        assert code == 403  # browser origin may not register
        code, data = _post(base, "/register-nonce", {"nonce": NONCE},
                           origin=None, headers={"X-Local-Forward": "1"})
        assert code == 200 and m.AUTO_PAIR.pending
        code, data = _post(base, "/pair", {"nonce": NONCE})
        assert code == 200 and data["token"] == m.TOKEN
    finally:
        srv.shutdown(); srv.server_close()


def test_health_advertises_protocol_without_token():
    h = m.health_payload()
    assert h["protocol_scheme"] == "laptop-longevity"
    assert "auto-pair" in h["capabilities"]
    assert m.TOKEN not in json.dumps(h)


def test_installers_embed_current_scanner_and_register_protocol():
    scanner = open("scanner_downloads/full_scanner.py", "rb").read()
    for name in ("install-agent-linux.sh", "install-agent-macos.command",
                 "install-agent-windows.bat"):
        text = open(os.path.join("scanner_downloads", name)).read()
        assert "same folder" not in text.lower(), name
        assert "laptop-longevity" in text, name
        if name.endswith(".bat"):
            chunks = re.findall(r'echo ([A-Za-z0-9+/=]+)>>"%INSTALL_DIR%', text)
        else:
            block = text.split("data = (", 1)[1].split(")", 1)[0]
            chunks = re.findall(r'"([A-Za-z0-9+/=]+)"', block)
        assert base64.b64decode("".join(chunks)) == scanner, name
    linux = open("scanner_downloads/install-agent-linux.sh").read()
    assert "x-scheme-handler/laptop-longevity" in linux and "xdg-mime" in linux
    win = open("scanner_downloads/install-agent-windows.bat").read()
    assert r"HKCU\Software\Classes\laptop-longevity" in win
    assert "HKLM" not in win
    mac = open("scanner_downloads/install-agent-macos.command").read()
    assert "CFBundleURLSchemes" in mac and "lsregister" in mac
    # Full local app embedded too: desktop icon opens local UI.
    for name in ("install-agent-linux.sh", "install-agent-macos.command",
                 "install-agent-windows.bat"):
        text = open(os.path.join("scanner_downloads", name)).read()
        assert "start-app" in text, name
    linux = open("scanner_downloads/install-agent-linux.sh").read()
    assert "Name=Laptop Longevity" in linux  # desktop app icon
    blocks = linux.split("data = (")[1:]
    assert len(blocks) == 2  # agent payload + app zip payload
    app_zip = base64.b64decode("".join(
        re.findall(r'"([A-Za-z0-9+/=]+)"', blocks[1].split(")", 1)[0])))
    import io, zipfile
    names = zipfile.ZipFile(io.BytesIO(app_zip)).namelist()
    assert "app.py" in names and "frontend/dist/index.html" in names
    assert not any(".env" in n or "data-portable" in n for n in names)
