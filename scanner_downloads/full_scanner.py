#!/usr/bin/env python3
"""Laptop Longevity Full Scanner (standalone, standard library only).

You launch this yourself. It binds ONLY to 127.0.0.1, prints a one-time
pairing token, and serves a single scan endpoint to the Laptop Longevity
website when you paste that token there and give explicit consent.
It never uploads anything by itself and never reads personal files/secrets.
Stop it any time with Ctrl+C.
"""
import argparse, hmac, json, os, platform, re, secrets, shutil, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED_ORIGINS = {
    "https://laptop-longevity-stages1-5.vercel.app",
    "https://laptop-longevity-zeyaid.vercel.app",
}
LOCAL_ORIGIN_RE = re.compile(r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$")
TOKEN_TTL_SECONDS = 600  # pairing token expires 10 minutes after launch


class PairingToken:
    """Single-use pairing token with expiry.

    Consumption is atomic: the check-and-mark-used happens entirely inside
    one lock, so concurrent requests with the same token can never both
    succeed -- exactly one wins, the rest see "already used". A wrong token
    does not consume the real one.
    """

    def __init__(self, ttl=TOKEN_TTL_SECONDS, clock=time.monotonic):
        self.value = secrets.token_urlsafe(24)
        self._expires_at = clock() + ttl
        self._clock = clock
        self._used = False
        self._lock = threading.Lock()

    def consume(self, candidate):
        """Atomically validate + burn the token. Returns (ok, reason)."""
        with self._lock:
            if self._used:
                return False, "pairing token already used; restart the scanner for a new token"
            if self._clock() >= self._expires_at:
                return False, "pairing token expired; restart the scanner for a new token"
            if not candidate or not hmac.compare_digest(candidate, self.value):
                return False, "invalid pairing token"
            self._used = True
            return True, ""


PAIRING = PairingToken()
TOKEN = PAIRING.value  # printed once at launch; burned on first valid use


def _ram_gb():
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        return round(int(line.split()[1]) / 1024 / 1024, 1)
        elif sys.platform == "win32":
            import ctypes
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MS(); ms.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return round(ms.ullTotalPhys / 1e9, 1)
        elif sys.platform == "darwin":
            return round(int(os.popen("sysctl -n hw.memsize").read()) / 1e9, 1)
    except Exception:
        return None
    return None


def _battery():
    """Linux sysfs battery health/charge. Other OSes: unavailable (honest)."""
    base = "/sys/class/power_supply"
    try:
        for name in sorted(os.listdir(base)):
            p = os.path.join(base, name)
            if open(os.path.join(p, "type")).read().strip() != "Battery":
                continue
            def num(fn):
                try: return float(open(os.path.join(p, fn)).read())
                except Exception: return None
            full, design, cap = num("energy_full"), num("energy_full_design"), num("capacity")
            if full is None:  # charge_* variant (microAh)
                full, design = num("charge_full"), num("charge_full_design")
            health = round(full / design * 100, 1) if full and design else None
            return {"charge_percent": cap, "health_percent": health,
                    "status": (open(os.path.join(p, "status")).read().strip()
                               if os.path.exists(os.path.join(p, "status")) else None)}
    except Exception:
        pass
    return None


def collect():
    """Hardware summary only: no files, no serials, no usernames/hostnames."""
    disk = shutil.disk_usage(os.path.expanduser("~"))
    battery = _battery()
    return {
        "scanner": "laptop-longevity-full-scanner", "version": "1.0",
        "os": platform.system(), "os_release": platform.release()[:40],
        "arch": platform.machine()[:20],
        "cpu_cores_logical": os.cpu_count(),
        "ram_gb": _ram_gb(),
        "storage_total_gb": round(disk.total / 1e9, 1),
        "storage_free_gb": round(disk.free / 1e9, 1),
        "battery": battery,
        "scanned_at": int(time.time()),
        # Precise capability statement: only the fields above are measured.
        # GPU, disk SMART/wear and CPU model/temperature are NOT measured by
        # this scanner on any OS; battery health is measured on Linux only
        # (sysfs) and is unavailable on Windows/macOS.
        "unavailable": ["GPU", "disk SMART/wear", "CPU model", "CPU temperature"]
                       + ([] if battery and battery.get("health_percent") is not None
                          else ["battery health"]),
    }


def valid_host(host):
    """Proper Host parsing: hostname[:port] or [ipv6][:port].

    Rejects malformed values, userinfo, paths, whitespace, and invalid
    ports instead of naively splitting on ':'.
    """
    if not host or host != host.strip() or any(ch in host for ch in " /@\\"):
        return False
    if host.startswith("["):
        end = host.find("]")
        if end == -1:
            return False
        name, rest = host[1:end], host[end + 1:]
        if rest:
            if not rest.startswith(":"):
                return False
            port = rest[1:]
        else:
            port = None
    else:
        if host.count(":") > 1:
            return False
        name, _, port = host.partition(":")
        port = port or None
        if ":" in host and not port:
            return False
    if port is not None:
        if not port.isdigit() or not (1 <= int(port) <= 65535):
            return False
    return name in ("127.0.0.1", "localhost", "::1")


def origin_allowed(origin):
    return bool(origin) and (origin in ALLOWED_ORIGINS or bool(LOCAL_ORIGIN_RE.match(origin)))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet; token never logged
        pass

    def _send(self, code, obj, origin=None):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if origin and origin_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def _guard(self):
        """Host (DNS-rebinding) + Origin (CSRF) checks. Returns origin or None."""
        if not valid_host(self.headers.get("host")):
            self._send(403, {"detail": "forbidden host"}); return None
        origin = self.headers.get("origin")
        if origin and not origin_allowed(origin):
            self._send(403, {"detail": "origin not allowed"}); return None
        return origin or ""

    def do_OPTIONS(self):
        origin = self._guard()
        if origin is None: return
        self.send_response(204)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Pairing-Token")
        self.end_headers()

    def do_GET(self):
        origin = self._guard()
        if origin is None: return
        if self.path == "/health":  # no data, just liveness
            self._send(200, {"ok": True, "scanner": "laptop-longevity-full-scanner"}, origin)
        else:
            self._send(404, {"detail": "not found"}, origin)

    def do_POST(self):
        origin = self._guard()
        if origin is None: return
        if self.path != "/scan":
            self._send(404, {"detail": "not found"}, origin); return
        # The website fetch always sends an Origin; requiring an allowed one
        # (not merely rejecting a disallowed one) blocks CSRF/simple-form and
        # non-browser callers that omit it.
        if not origin:
            self._send(403, {"detail": "origin required"}, origin); return
        if "application/json" not in (self.headers.get("content-type") or ""):
            self._send(415, {"detail": "json required"}, origin); return
        # Validate request correctness BEFORE consuming the token, so an
        # invalid/oversized request never burns the single-use token.
        raw_length = self.headers.get("content-length")
        try:
            length = int(raw_length) if raw_length is not None else 0
        except ValueError:
            self._send(400, {"detail": "invalid content-length"}, origin); return
        if length < 0:
            self._send(400, {"detail": "invalid content-length"}, origin); return
        if length > 4096:
            self._send(413, {"detail": "body too large"}, origin); return
        body = self.rfile.read(length) if length else b""
        if body:
            try:
                json.loads(body)
            except ValueError:
                self._send(400, {"detail": "invalid json"}, origin); return
        ok, reason = PAIRING.consume(self.headers.get("x-pairing-token") or "")
        if not ok:
            self._send(401, {"detail": reason}, origin); return
        print("Scan requested from the website and approved by your token. Scanning…")
        self._send(200, collect(), origin)


def main():
    ap = argparse.ArgumentParser(description="Laptop Longevity Full Scanner")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("Laptop Longevity Full Scanner is running on this computer only.", flush=True)
    print(f"Pairing token (paste it into the website): {TOKEN}", flush=True)
    print(f"Token is single-use and expires in {TOKEN_TTL_SECONDS // 60} minutes. "
          "Restart the scanner to get a new one.", flush=True)
    print("Nothing is uploaded by this program. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
