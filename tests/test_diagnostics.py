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
        for commands in os_cmds.values():
            assert isinstance(commands, list) and commands
            for argv in commands:
                assert isinstance(argv, list) and all(isinstance(a, str) for a in argv)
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


# ── One-click local agent: health, session, categories, installers ──────
def test_categories_expanded_all_os_with_aliases():
    assert m.DIAGNOSTIC_CATEGORIES == ["system", "cpu", "ram", "gpu",
                                       "storage", "smart", "battery", "temps"]
    for os_key in ("linux", "windows", "macos"):
        assert sorted(m.DIAGNOSTICS[os_key]) == sorted(m.DIAGNOSTIC_CATEGORIES)
    # Legacy IDs from the first diagnostics UI still resolve.
    assert m.diagnostic_commands("os", "linux") == m.DIAGNOSTICS["linux"]["system"]
    assert m.diagnostic_commands("memory", "linux") == m.DIAGNOSTICS["linux"]["ram"]
    assert m.diagnostic_commands("disk", "linux") == m.DIAGNOSTICS["linux"]["storage"]
    assert m.diagnostic_commands("evil", "linux") is None


def test_allowlist_no_admin_no_identifiers():
    for os_cmds in m.DIAGNOSTICS.values():
        for commands in os_cmds.values():
            for argv in commands:
                joined = " ".join(argv).lower()
                assert "sudo" not in joined and "runas" not in joined
                assert "serial" not in joined and "hostname" not in joined
                assert "uname -a" not in joined  # would leak the hostname


def test_permission_denied_classification():
    class R:
        returncode = 1; stdout = ""; stderr = "smartctl: Permission denied"
    r = m.run_diagnostic("smart", True, runner=lambda *a, **k: R())
    assert r["status"] == "permission-denied"
    class R2:
        returncode = 1; stdout = ""; stderr = "no such device"
    assert m.run_diagnostic("smart", True, runner=lambda *a, **k: R2())["status"] == "unavailable"
    def missing(*a, **k):
        raise FileNotFoundError
    assert m.run_diagnostic("temps", True, runner=missing)["status"] == "unavailable"


def test_health_payload_no_hardware_no_token():
    h = m.health_payload()
    assert h["ok"] and h["version"] == m.AGENT_VERSION
    assert h["capabilities"] == ["scan", "diagnostics", "shutdown", "auto-pair", "protocol-launch"]
    assert h["pairing_required"] is True
    assert h["diagnostic_categories"] == m.DIAGNOSTIC_CATEGORIES
    for key in ("cpu_model", "ram_gb", "model", "battery", "disk", "token"):
        assert key not in h


def _agent_server():
    import threading
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t, f"http://127.0.0.1:{srv.server_address[1]}"


def test_health_endpoint_no_token_and_shutdown_requires_token():
    import json, urllib.request, urllib.error
    srv, thread, base = _agent_server()
    origin = {"Origin": "https://laptop-longevity-stages1-5.vercel.app"}
    try:
        req = urllib.request.Request(base + "/health", headers=origin)
        with urllib.request.urlopen(req, timeout=5) as r:
            body = json.load(r)
        assert r.status == 200 and body["agent"] == "laptop-longevity-local-agent"
        assert "cpu_model" not in body
        def shutdown(token):
            req = urllib.request.Request(
                base + "/shutdown", data=b"{}", method="POST",
                headers={**origin, "Content-Type": "application/json",
                         "X-Pairing-Token": token})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.load(r)
            except urllib.error.HTTPError as e:
                return e.code, json.load(e)
        assert shutdown("wrong")[0] == 401
        code, body = shutdown(m.TOKEN)
        assert code == 200 and body["shutting_down"] is True
        thread.join(timeout=5)
        assert not thread.is_alive()  # server really stopped
    finally:
        srv.shutdown(); srv.server_close()


def test_session_idle_expiry_and_tracked_cleanup(tmp_path):
    import os
    now = [1000.0]
    session = m.AgentSession(idle_timeout=900, clock=lambda: now[0])
    assert not session.expired()
    now[0] += 899
    assert not session.expired()
    session.touch()  # authenticated activity resets the idle clock
    now[0] += 899
    assert not session.expired()
    now[0] += 1
    assert session.expired()
    # Tracked temp files are removed; outside paths are refused/untouched.
    inside = os.path.join(session.temp_dir, "scratch.txt")
    open(inside, "w").write("x")
    session.register_temp(inside)
    outside = tmp_path / "keep.txt"; outside.write_text("keep")
    try:
        session.register_temp(str(outside)); assert False, "must refuse outside path"
    except ValueError:
        pass
    session.cleanup()
    assert not os.path.exists(inside) and not os.path.exists(session.temp_dir)
    assert outside.read_text() == "keep"


def test_idle_watchdog_shuts_server_down():
    import threading, time
    srv, thread, base = _agent_server()
    session = m.AgentSession(idle_timeout=0.2)
    watchdog = threading.Thread(target=m.idle_watchdog, args=(srv, session),
                                kwargs={"poll_seconds": 0.05}, daemon=True)
    watchdog.start()
    thread.join(timeout=5)
    assert not thread.is_alive()
    srv.server_close()


INSTALLERS = {
    "install-agent-windows.bat": "%LOCALAPPDATA%\\LaptopLongevityAgent",
    "install-agent-linux.sh": ".local/share/laptop-longevity-agent",
    "install-agent-macos.command": "Library/Application Support/LaptopLongevityAgent",
}


def test_installers_exist_no_admin_no_destructive_and_served():
    import os, re
    app_py = open("app.py").read()
    for name, install_dir in INSTALLERS.items():
        path = os.path.join("scanner_downloads", name)
        assert os.path.isfile(path), name
        text = open(path).read()
        assert install_dir in text
        assert "full_scanner.py" in text
        assert "start-agent" in text  # creates a start shortcut/script
        # Only executable lines count: comments/echo hints may mention
        # e.g. "no sudo needed" or how to install Python.
        # Exclude embedded base64 payload lines (random substrings).
        code = "\n".join(line for line in text.splitlines()
                          if not line.strip().lower().startswith(("#", "rem ", "echo", "printf", '"')))
        low = code.lower()
        for banned in ("sudo ", "runas", "rm -rf", "del /s", "rmdir /s",
                       "format ", "shutdown /", "net user", "hklm"):
            assert banned not in low, (name, banned)
        assert "administrator" not in low
        assert f'"{name}"' in app_py  # in the download allowlist


def test_linux_installer_real_run_in_temp_home(tmp_path):
    import os, shutil, subprocess
    if m._os_key() != "linux":
        return
    dl = tmp_path / "downloads"; dl.mkdir()
    # ONE file only: no full_scanner.py next to it, no same-folder step.
    shutil.copy("scanner_downloads/install-agent-linux.sh",
                dl / "install-agent-linux.sh")
    home = tmp_path / "home"; home.mkdir()
    r = subprocess.run(["sh", str(dl / "install-agent-linux.sh")],
                       capture_output=True, text=True, timeout=30,
                       env={**os.environ, "HOME": str(home), "LL_NO_START": "1", "LL_SKIP_DEPS": "1"})
    assert r.returncode == 0, r.stderr
    install = home / ".local/share/laptop-longevity-agent"
    assert (install / "full_scanner.py").is_file()
    assert os.access(install / "start-agent.sh", os.X_OK)
    desktop = home / ".local/share/applications/laptop-longevity-agent.desktop"
    assert "start-agent.sh" in desktop.read_text()
    # Protocol handler registered for one-click website launch.
    assert "x-scheme-handler/laptop-longevity" in desktop.read_text()
    assert "%u" in desktop.read_text()
    assert (install / "app/app.py").is_file()
    assert (install / "app/frontend/dist/index.html").is_file()
    assert os.access(install / "start-app.sh", os.X_OK)
    app_desktop = home / ".local/share/applications/laptop-longevity.desktop"
    assert "start-app.sh" in app_desktop.read_text()
    # Embedded agent is byte-identical to the shipped scanner.
    assert (install / "full_scanner.py").read_bytes() == \
        open("scanner_downloads/full_scanner.py", "rb").read()


def test_ui_commands_exactly_match_agent_allowlist():
    """The permission panel must show the EXACT allowlisted commands."""
    import json, shutil, subprocess
    node = shutil.which("node")
    if not node:
        return
    script = ("import('./frontend/src/api.js').then(m=>"
              "console.log(JSON.stringify(m.DIAGNOSTIC_COMMANDS)))")
    out = subprocess.run([node, "-e", script], capture_output=True, text=True,
                         timeout=30)
    assert out.returncode == 0, out.stderr
    ui = json.loads(out.stdout)
    for os_key, categories in m.DIAGNOSTICS.items():
        for category, commands in categories.items():
            exact = "\n".join(" ".join(argv) for argv in commands)
            assert ui[os_key][category] == exact, (os_key, category)


# ── Revoke: kill running work, block new work, invalidate token ────────
# Owner decision: consent is All-or-Nothing (one approval for all eight
# categories); there is deliberately no per-category selection.
def _fresh_session():
    """Swap in a fresh token/controller; returns restore callable."""
    old_pairing, old_ops, old_token = m.PAIRING, m.OPERATIONS, m.TOKEN
    m.PAIRING = m.PairingToken()
    m.OPERATIONS = m.OperationController()
    m.TOKEN = m.PAIRING.value
    def restore():
        m.PAIRING, m.OPERATIONS, m.TOKEN = old_pairing, old_ops, old_token
    return restore


def test_revoke_kills_running_diagnostic_immediately():
    import sys, threading, time
    restore = _fresh_session()
    os_key = m._os_key()
    original = m.DIAGNOSTICS[os_key]["system"]
    m.DIAGNOSTICS[os_key]["system"] = [
        [sys.executable, "-c", "import time; time.sleep(30)"]]
    result = {}
    try:
        t = threading.Thread(
            target=lambda: result.update(m.run_diagnostic("system", True)),
            daemon=True)
        start = time.monotonic(); t.start()
        deadline = start + 5
        while not m.OPERATIONS._processes and time.monotonic() < deadline:
            time.sleep(0.02)
        assert m.OPERATIONS._processes, "diagnostic subprocess never started"
        m.revoke_session()
        t.join(timeout=5)
        elapsed = time.monotonic() - start
        assert not t.is_alive(), "diagnostic kept running after revoke"
        assert elapsed < 10, f"revoke took {elapsed:.1f}s (command was 30s)"
        assert result["status"] == "permission-denied"
        assert "revoked" in result["detail"]
        assert not m.OPERATIONS._processes
    finally:
        m.DIAGNOSTICS[os_key]["system"] = original
        restore()


def test_revoke_kills_whole_process_group(tmp_path):
    import os, signal, sys, threading, time
    if os.name != "posix":
        return
    restore = _fresh_session()
    os_key = m._os_key()
    original = m.DIAGNOSTICS[os_key]["system"]
    pid_file = tmp_path / "child.pid"
    script = ("import subprocess,sys,time;"
              "c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
              f"open({str(pid_file)!r},'w').write(str(c.pid));time.sleep(30)")
    m.DIAGNOSTICS[os_key]["system"] = [[sys.executable, "-c", script]]
    try:
        t = threading.Thread(target=lambda: m.run_diagnostic("system", True),
                             daemon=True)
        t.start()
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        child_pid = int(pid_file.read_text())
        os.kill(child_pid, 0)  # child alive before revoke
        m.revoke_session()
        t.join(timeout=5)
        assert not t.is_alive()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.kill(child_pid, 0)
            except ProcessLookupError:
                break
            # A zombie reparented to init may linger briefly; check state.
            try:
                state = open(f"/proc/{child_pid}/stat").read().rsplit(") ", 1)[1][0]
                if state == "Z":
                    break
            except OSError:
                break
            time.sleep(0.05)
        else:
            raise AssertionError("child process survived revoke")
    finally:
        m.DIAGNOSTICS[os_key]["system"] = original
        restore()


def test_token_invalid_and_no_new_ops_after_revoke():
    restore = _fresh_session()
    try:
        token = m.TOKEN
        assert m.PAIRING.verify(token)[0]
        m.revoke_session()
        for check in (m.PAIRING.verify, m.PAIRING.consume,
                      m.PAIRING.verify_for_shutdown):
            ok, reason = check(token)
            assert not ok and "revoked" in reason
        calls = []
        def runner(*a, **k):
            calls.append(a)
            class R: returncode = 0; stdout = "x"; stderr = ""
            return R()
        r = m.run_diagnostic("system", True, runner=runner)
        assert r["status"] == "permission-denied" and "revoked" in r["detail"]
        assert calls == [], "a new operation started after revoke"
    finally:
        restore()


def test_shutdown_endpoint_revokes_running_diagnostic():
    import json, sys, threading, time, urllib.request, urllib.error
    restore = _fresh_session()
    os_key = m._os_key()
    original = m.DIAGNOSTICS[os_key]["system"]
    m.DIAGNOSTICS[os_key]["system"] = [
        [sys.executable, "-c", "import time; time.sleep(30)"]]
    srv, thread, base = _agent_server()
    origin = {"Origin": "https://laptop-longevity-stages1-5.vercel.app",
              "Content-Type": "application/json",
              "X-Pairing-Token": m.TOKEN}
    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                     method="POST", headers=origin)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    diag = {}
    try:
        t = threading.Thread(
            target=lambda: diag.update(
                zip(("code", "body"), post("/diagnostic",
                                           {"id": "system", "approved": True}))),
            daemon=True)
        start = time.monotonic(); t.start()
        deadline = start + 5
        while not m.OPERATIONS._processes and time.monotonic() < deadline:
            time.sleep(0.02)
        assert m.OPERATIONS._processes
        code, body = post("/shutdown", {})  # website revoke path
        assert code == 200 and body["session_revoked"] is True
        t.join(timeout=5)
        assert not t.is_alive(), "running diagnostic survived revoke"
        assert time.monotonic() - start < 10
        assert diag["code"] == 403
        assert diag["body"]["status"] == "permission-denied"
        assert "revoked" in diag["body"]["detail"]
        assert not m.PAIRING.verify(m.TOKEN)[0]  # token explicitly invalid
        thread.join(timeout=5)
        assert not thread.is_alive()  # agent server stopped
    finally:
        m.DIAGNOSTICS[os_key]["system"] = original
        srv.shutdown(); srv.server_close()
        restore()
