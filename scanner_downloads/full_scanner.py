#!/usr/bin/env python3
"""Laptop Longevity Full Scanner (standalone, standard library only).

The website launches this through the laptop-longevity:// protocol
after a one-time installer registers it. It binds ONLY to 127.0.0.1 and
auto-pairs with the tab that launched it (one-time nonce, allowed origin
only) -- no token pasting. A printed token remains as manual fallback. It never uploads anything by
itself and never reads personal files, passwords, keys, serial numbers,
hostnames, or usernames. Stop it any time with Ctrl+C.

Hardware reading logic is ported from the project's collectors.py into
this single stdlib-only file, because visitors download only this script.
Every value is measured from this machine or reported as unavailable with
a reason -- nothing is invented. Windows/macOS paths are written from the
same collectors logic but must be verified on real machines.
"""
import argparse, base64, hmac, json, os, platform, plistlib, re, secrets
import shlex, shutil, signal, subprocess, sys, tempfile, threading, time
import urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED_ORIGINS = {
    "https://laptop-longevity-stages1-5.vercel.app",
    "https://laptop-longevity-zeyaid.vercel.app",
}
LOCAL_ORIGIN_RE = re.compile(r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$")
TOKEN_TTL_SECONDS = 600  # pairing token expires 10 minutes after launch
AGENT_VERSION = "2.2"
AGENT_NAME = "laptop-longevity-local-agent"
IDLE_TIMEOUT_SECONDS = 900  # auto-exit after 15 min without authenticated activity
CAPABILITIES = ["scan", "diagnostics", "shutdown", "auto-pair", "protocol-launch"]
PROTOCOL_SCHEME = "laptop-longevity"
SITE_URL = "https://laptop-longevity-stages1-5.vercel.app/"
NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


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
        self._revoked = False
        self._lock = threading.Lock()

    def revoke(self):
        """Explicitly invalidate this session/token (owner revoked)."""
        with self._lock:
            self._revoked = True

    @property
    def revoked(self):
        with self._lock:
            return self._revoked

    def consume(self, candidate):
        """Atomically validate + burn the token. Returns (ok, reason)."""
        with self._lock:
            if self._revoked:
                return False, "session revoked; restart the scanner for a new token"
            if self._used:
                return False, "pairing token already used; restart the scanner for a new token"
            if self._clock() >= self._expires_at:
                return False, "pairing token expired; restart the scanner for a new token"
            if not candidate or not hmac.compare_digest(candidate, self.value):
                return False, "invalid pairing token"
            self._used = True
            return True, ""


    def verify_for_shutdown(self, candidate):
        """Shutdown only: the owner's token may stop the agent even after
        the single scan consumed it (stopping is not reading data)."""
        with self._lock:
            if self._revoked:
                return False, "session revoked; restart the scanner for a new token"
            if not candidate or not hmac.compare_digest(candidate, self.value):
                return False, "invalid pairing token"
            return True, ""

    def verify(self, candidate):
        with self._lock:
            if self._revoked: return False, "session revoked; restart the scanner for a new token"
            if self._used: return False, "pairing token already used"
            if self._clock() >= self._expires_at: return False, "pairing token expired"
            if not candidate or not hmac.compare_digest(candidate, self.value):
                return False, "invalid pairing token"
            return True, ""

class AutoPair:
    """One-time nonce handed to the agent by the website tab that
    launched it via laptop-longevity://start?nonce=... . The tab then
    POSTs the same nonce from an allowed origin to /pair and receives
    the pairing token -- no copy/paste. Single use, expires, and a
    wrong nonce never burns the real one."""
    def __init__(self, ttl=TOKEN_TTL_SECONDS, clock=time.monotonic):
        self._ttl, self._clock = ttl, clock
        self._nonce, self._expires_at = None, 0.0
        self._lock = threading.Lock()
    def register(self, nonce):
        if not nonce or not NONCE_RE.match(nonce):
            return False
        with self._lock:
            self._nonce = nonce
            self._expires_at = self._clock() + self._ttl
        return True
    @property
    def pending(self):
        with self._lock:
            return bool(self._nonce) and self._clock() < self._expires_at
    def claim(self, nonce):
        with self._lock:
            if not self._nonce:
                return False, "no auto-pairing pending; use the printed token"
            if self._clock() >= self._expires_at:
                self._nonce = None
                return False, "auto-pairing expired; click Scan my device again"
            if not nonce or not hmac.compare_digest(nonce, self._nonce):
                return False, "invalid auto-pairing nonce"
            self._nonce = None
            return True, ""
    def clear(self):
        with self._lock:
            self._nonce = None

AUTO_PAIR = AutoPair()

def parse_protocol_url(url):
    """laptop-longevity://start?nonce=... -> nonce, else None."""
    try:
        u = urllib.parse.urlparse(url or "")
    except ValueError:
        return None
    if u.scheme != PROTOCOL_SCHEME or u.netloc != "start":
        return None
    nonce = (urllib.parse.parse_qs(u.query).get("nonce") or [""])[0]
    return nonce if NONCE_RE.match(nonce) else None

def forward_nonce(port, nonce):
    """Second launch while agent already runs: hand nonce to it locally."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/register-nonce",
        data=json.dumps({"nonce": nonce}).encode(),
        headers={"Content-Type": "application/json",
                 "X-Local-Forward": "1"}, method="POST")
    with urllib.request.urlopen(req, timeout=3) as r:
        return r.status == 200


PAIRING = PairingToken()
TOKEN = PAIRING.value  # printed once at launch; burned on first valid use


class OperationController:
    """Tracks running diagnostic/scan subprocesses so revoke can stop them.

    Revoke is terminal for the session: it flips the revoked flag first
    (no new operation may start or register), then terminates every
    running process group, escalating to kill after a short grace period.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._revoked = False
        self._processes = set()

    @property
    def revoked(self):
        with self._lock:
            return self._revoked

    def register(self, proc):
        """Track a just-started process; False (and caller must kill it)
        if the session was revoked in the race before registration."""
        with self._lock:
            if self._revoked:
                return False
            self._processes.add(proc)
            return True

    def unregister(self, proc):
        with self._lock:
            self._processes.discard(proc)

    @staticmethod
    def _signal_group(proc, sig):
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(proc.pid), sig)
            elif sig == signal.SIGTERM:
                proc.terminate()
            else:
                proc.kill()
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.terminate() if sig == signal.SIGTERM else proc.kill()
            except Exception:
                pass

    def revoke(self, grace_seconds=2.0):
        with self._lock:
            self._revoked = True
            processes = list(self._processes)
        for proc in processes:
            if proc.poll() is None:
                self._signal_group(proc, signal.SIGTERM)
        deadline = time.monotonic() + grace_seconds
        for proc in processes:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                pass
        for proc in processes:
            if proc.poll() is None:
                self._signal_group(proc, signal.SIGKILL)
        for proc in processes:
            try:
                proc.wait(timeout=2)
            except Exception:
                pass


OPERATIONS = OperationController()


def revoke_session():
    """Owner revoked permission: stop running work, block new work, and
    explicitly invalidate the pairing token/session."""
    OPERATIONS.revoke()
    PAIRING.revoke()
    AUTO_PAIR.clear()


class _Result:
    def __init__(self, returncode, stdout, stderr):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _managed_run(argv, timeout=10, cwd=None, env=None):
    """Run one fixed argv (shell=False) tracked for immediate revoke."""
    if OPERATIONS.revoked:
        raise PermissionError("session revoked")
    kwargs = {}
    if os.name == "posix":
        kwargs["start_new_session"] = True  # own process group for killpg
    elif os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    proc = subprocess.Popen(argv, shell=False, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True,
                            cwd=cwd, env=env, **kwargs)
    if not OPERATIONS.register(proc):  # revoked in the startup race
        OperationController._signal_group(proc, signal.SIGKILL)
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
        raise PermissionError("session revoked")
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        OperationController._signal_group(proc, signal.SIGKILL)
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass
        raise
    finally:
        OPERATIONS.unregister(proc)
    return _Result(proc.returncode, stdout or "", stderr or "")


# ───────────────────────── small helpers (from collectors.py) ─────────────────────────
def run(cmd, timeout=15):
    try:
        return _managed_run(cmd, timeout=timeout).stdout or ""
    except Exception:
        return ""


def read_file(path):
    try:
        with open(path, errors="ignore") as f:
            return f.read().strip()
    except Exception:
        return None


def to_float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _ram_gb():
    try:
        if sys.platform.startswith("linux"):
            for line in (read_file("/proc/meminfo") or "").splitlines():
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
            return round(int(run(["sysctl", "-n", "hw.memsize"], 5)) / 1e9, 1)
    except Exception:
        return None
    return None


def nvidia_gpus():
    """Real GPU name / VRAM / temperature from the NVIDIA driver when present."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    out = run([exe, "--query-gpu=name,memory.total,temperature.gpu",
               "--format=csv,noheader,nounits"], 15)
    gpus = []
    for line in out.strip().splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) >= 3 and parts[0]:
            mem, tmp = to_float(parts[1]), to_float(parts[2])
            gpus.append({"name": parts[0][:120],
                         "vram_gb": round(mem / 1024, 1) if mem else None,
                         "temp_c": tmp if tmp and 0 < tmp < 125 else None})
    return gpus


# ───────────────────────── SMART (smartctl, optional) ─────────────────────────
def parse_smartctl_json(js):
    """Normalise `smartctl -a -j` output (NVMe + SATA) -- ported from collectors.py."""
    if not isinstance(js, dict):
        return {}
    d = {"name": js.get("model_name")}
    dev = js.get("device") or {}
    rot = js.get("rotation_rate")
    if dev.get("type") == "nvme" or js.get("nvme_smart_health_information_log"):
        d["type"] = "nvme"
    elif isinstance(rot, int) and rot > 0:
        d["type"] = "hdd"
    elif js.get("model_name"):
        d["type"] = "ssd"
    if (js.get("user_capacity") or {}).get("bytes"):
        d["size_gb"] = round(js["user_capacity"]["bytes"] / 1e9)
    pot = (js.get("power_on_time") or {}).get("hours")
    if pot is not None:
        d["power_on_hours"] = pot
    t = (js.get("temperature") or {}).get("current")
    if t is not None and 0 < t < 125:
        d["temp_c"] = t
    ss = js.get("smart_status")
    if isinstance(ss, dict) and ss.get("passed") is not None:
        d["smart_ok"] = bool(ss["passed"])
        d["smart_reason"] = "smartctl overall-health"
    nv = js.get("nvme_smart_health_information_log")
    if nv:
        if nv.get("percentage_used") is not None:
            d["wear_percent"] = float(nv["percentage_used"])
        if nv.get("data_units_written") is not None:
            d["written_tb"] = round(nv["data_units_written"] * 512000 / 1e12, 2)
        if nv.get("power_on_hours") is not None:
            d["power_on_hours"] = nv["power_on_hours"]
        if nv.get("temperature") is not None and 0 < nv["temperature"] < 125:
            d["temp_c"] = nv["temperature"]
        d["errors"] = int(nv.get("media_errors") or 0)
        if nv.get("critical_warning"):
            d["smart_ok"] = False
            d["smart_reason"] = f"NVMe critical_warning={nv['critical_warning']}"
        return {k: v for k, v in d.items() if v is not None}
    table = (js.get("ata_smart_attributes") or {}).get("table") or []
    by_id = {a.get("id"): a for a in table if isinstance(a, dict)}
    for aid in (177, 231, 233, 202, 169, 245):  # normalized value = % life remaining
        a = by_id.get(aid)
        if a and a.get("value") is not None and 0 < a["value"] <= 100:
            d["wear_percent"] = float(100 - a["value"])
            break
    a = by_id.get(241)
    if a and "lba" in (a.get("name") or "").lower():
        raw = (a.get("raw") or {}).get("value")
        if raw:
            tb = raw * (js.get("logical_block_size") or 512) / 1e12
            if 0 < tb < 5000:
                d["written_tb"] = round(tb, 2)
    d["errors"] = sum(int((by_id.get(i, {}).get("raw") or {}).get("value") or 0)
                      for i in (5, 197, 198))
    return {k: v for k, v in d.items() if v is not None}


def smartctl_best(hint="", device=None):
    """Run smartctl if installed; return (disk_dict, reason_if_unavailable)."""
    exe = shutil.which("smartctl")
    if not exe:
        return {}, "smartmontools (smartctl) is not installed"
    devs = [device] if device else []
    if not devs:
        try:
            scan = json.loads(run([exe, "--scan", "-j"], 15) or "{}")
            devs = [x.get("name") for x in scan.get("devices", []) if x.get("name")][:4]
        except Exception:
            devs = []
    best, hint_l = {}, (hint or "").lower()
    for name in devs:
        try:
            info = parse_smartctl_json(json.loads(run([exe, "-a", "-j", name], 30) or "{}"))
        except Exception:
            info = {}
        if not info:
            continue
        if not best:
            best = info
        if hint_l and info.get("name") and (info["name"].lower() in hint_l
                                            or hint_l in info["name"].lower()):
            return info, None
    if best:
        return best, None
    return {}, "smartctl could not read the disk (it may need administrator/sudo rights)"


# ───────────────────────── Linux ─────────────────────────
def linux_cpu_name_text(txt):
    for key in ("model name", "Model", "Hardware", "cpu model"):
        m = re.search(r"^" + key + r"\s*:\s*(.+)$", txt or "", re.M)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()[:120]
    return None


def linux_physical_cores(txt):
    ids = set(re.findall(r"^physical id\s*:\s*(\d+).*?^core id\s*:\s*(\d+)",
                         txt or "", re.M | re.S))
    if ids:
        return len(ids)
    m = re.search(r"^cpu cores\s*:\s*(\d+)", txt or "", re.M)
    return int(m.group(1)) if m else None


def linux_gpus():
    names = []
    for line in run(["lspci", "-mm"], 10).splitlines():
        if re.search(r"VGA compatible|3D controller|Display controller", line):
            try:
                f = shlex.split(line)
            except ValueError:
                continue
            if len(f) >= 4:
                dev = re.sub(r"^.*\[(.+)\]$", r"\1", f[3])
                vendor = re.sub(r"Corporation|Inc\.|\[|\]", "", f[2]).strip()
                names.append({"name": f"{vendor} {dev}".strip()[:120],
                              "vram_gb": None, "temp_c": None})
    return names


def linux_cpu_temp():
    """Real hwmon/thermal-zone sensor when the OS exposes one. Never invented."""
    base = "/sys/class/hwmon"
    try:
        for entry in sorted(os.listdir(base)):
            name = read_file(os.path.join(base, entry, "name")) or ""
            if name not in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
                continue
            vals = []
            for fn in sorted(os.listdir(os.path.join(base, entry))):
                if re.match(r"temp\d+_input$", fn):
                    v = to_float(read_file(os.path.join(base, entry, fn)))
                    if v and 0 < v / 1000 < 125:
                        vals.append(v / 1000)
            if vals:
                return round(max(vals), 1)
    except Exception:
        pass
    try:
        for entry in sorted(os.listdir("/sys/class/thermal")):
            if not entry.startswith("thermal_zone"):
                continue
            ztype = read_file(f"/sys/class/thermal/{entry}/type") or ""
            if ztype not in ("x86_pkg_temp", "cpu-thermal", "acpitz"):
                continue
            v = to_float(read_file(f"/sys/class/thermal/{entry}/temp"))
            if v and 0 < v / 1000 < 125:
                return round(v / 1000, 1)
    except Exception:
        pass
    return None


def linux_battery():
    """sysfs battery charge/health/cycles (collectors.linux_batteries, simplified)."""
    base = "/sys/class/power_supply"
    try:
        for name in sorted(os.listdir(base)):
            p = os.path.join(base, name)
            if read_file(os.path.join(p, "type")) != "Battery":
                continue
            if (read_file(os.path.join(p, "scope")) or "").lower() == "device":
                continue  # mouse/headset batteries
            full = to_float(read_file(os.path.join(p, "energy_full")))
            design = to_float(read_file(os.path.join(p, "energy_full_design")))
            if not (full and design):
                full = to_float(read_file(os.path.join(p, "charge_full")))
                design = to_float(read_file(os.path.join(p, "charge_full_design")))
            health = round(full / design * 100, 1) if full and design else None
            cycles = to_float(read_file(os.path.join(p, "cycle_count")))
            return {"charge_percent": to_float(read_file(os.path.join(p, "capacity"))),
                    "health_percent": health,
                    "cycles": int(cycles) if cycles and cycles > 0 else None,
                    "status": read_file(os.path.join(p, "status"))}
    except Exception:
        pass
    return None


def linux_model():
    vendor = read_file("/sys/class/dmi/id/sys_vendor")
    name = read_file("/sys/class/dmi/id/product_name")
    bad = {"", "none", "to be filled by o.e.m.", "default string",
           "system product name", "not applicable"}
    parts = [x for x in (vendor, name) if x and x.lower() not in bad]
    return " ".join(parts)[:120] or None


def linux_disk():
    dev = None
    src = run(["findmnt", "-no", "SOURCE", "/"], 5).strip()
    if src.startswith("/dev/"):
        pk = run(["lsblk", "-no", "PKNAME", src], 5).strip().splitlines()
        dev = pk[0].strip() if pk and pk[0] else os.path.basename(src)
    if not dev:
        try:
            for n in sorted(os.listdir("/sys/block")):
                if not re.match(r"(loop|ram|zram|dm-|sr|fd)", n):
                    dev = n
                    break
        except Exception:
            pass
    disk = {}
    if dev:
        rot = read_file(f"/sys/block/{dev}/queue/rotational")
        disk["type"] = "nvme" if dev.startswith("nvme") else ("hdd" if rot == "1" else "ssd")
        model = read_file(f"/sys/block/{dev}/device/model")
        if model:
            disk["name"] = model.strip()[:120]
        sz = to_float(read_file(f"/sys/block/{dev}/size"))
        if sz:
            disk["size_gb"] = round(sz * 512 / 1e9)
    smart, reason = smartctl_best(disk.get("name") or "",
                                  device=f"/dev/{dev}" if dev else None)
    for k, v in smart.items():
        if v is not None and k != "name":
            disk[k] = v
    if smart.get("name") and not disk.get("name"):
        disk["name"] = smart["name"][:120]
    return disk or None, (None if smart else reason)


def collect_linux(out, reasons):
    cpuinfo = read_file("/proc/cpuinfo") or ""
    out["cpu_model"] = linux_cpu_name_text(cpuinfo)
    if not out["cpu_model"]:
        m = re.search(r"^Model name:\s*(.+)$", run(["lscpu"], 10), re.M)
        out["cpu_model"] = m.group(1).strip()[:120] if m else None
    out["cpu_cores_physical"] = linux_physical_cores(cpuinfo)
    out["cpu_temp_c"] = linux_cpu_temp()
    if out["cpu_temp_c"] is None:
        reasons["CPU temperature"] = "no CPU temperature sensor is exposed by this system"
    out["model"] = linux_model()
    gpus = linux_gpus()
    ng = nvidia_gpus()
    for g in ng:
        if not any("nvidia" in x["name"].lower() for x in gpus):
            gpus.append(g)
        else:
            for x in gpus:
                if "nvidia" in x["name"].lower():
                    x["vram_gb"] = x["vram_gb"] or g["vram_gb"]
                    x["temp_c"] = x["temp_c"] or g["temp_c"]
    out["gpus"] = gpus[:4]
    if not gpus:
        reasons["GPU"] = "lspci/nvidia-smi did not report a GPU (tools may be missing)"
    out["battery"] = linux_battery()
    if out["battery"] is None:
        reasons["battery health"] = "no readable battery was found (desktop or VM?)"
    out["disk"], smart_reason = linux_disk()
    if smart_reason:
        reasons["disk SMART/wear"] = smart_reason
    return out


# ───────────────────────── Windows ─────────────────────────
# Adapted from collectors.PS_SCRIPT. Deliberately NO UUID/serial/hostname.
PS_SCRIPT = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='SilentlyContinue'; $o=@{};
$o.cpu=Get-CimInstance Win32_Processor|Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors;
$o.gpu=@(Get-CimInstance Win32_VideoController|Select-Object Name,AdapterRAM);
$o.sys=Get-CimInstance Win32_ComputerSystem|Select-Object Manufacturer,Model;
$os=Get-CimInstance Win32_OperatingSystem; $o.os=$os.Caption;
$o.ram=@(Get-CimInstance Win32_PhysicalMemory|Select-Object Capacity,Speed,ConfiguredClockSpeed,SMBIOSMemoryType);
$sd=$null; try{$sd=(Get-Partition -DriveLetter ($env:SystemDrive.TrimEnd(':')) | Get-Disk).Number}catch{}; $o.sysdisk=$sd;
$o.disks=@(Get-PhysicalDisk|ForEach-Object{$r=$_|Get-StorageReliabilityCounter;[pscustomobject]@{Id=[string]$_.DeviceId;Name=$_.FriendlyName;Media=[string]$_.MediaType;Bus=[string]$_.BusType;Size=$_.Size;Health=[string]$_.HealthStatus;Wear=$r.Wear;POH=$r.PowerOnHours;Temp=$r.Temperature;Err=([int64]$r.ReadErrorsTotal+[int64]$r.WriteErrorsTotal)}});
$o.smart=@(Get-CimInstance -Namespace root/wmi -Class MSStorageDriver_FailurePredictStatus|Select-Object PredictFailure,Reason);
$o.thermal=@(Get-CimInstance -Namespace root/wmi -Class MSAcpi_ThermalZoneTemperature|Select-Object CurrentTemperature);
$o.batinfo=Get-CimInstance Win32_Battery|Select-Object -First 1 EstimatedChargeRemaining,BatteryStatus;
$sdta=@(Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData); $fcc=@(Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity); $cyc=@(Get-CimInstance -Namespace root/wmi -ClassName BatteryCycleCount);
if($sdta.Count -gt 0 -and $fcc.Count -gt 0){$o.bat=@{design=$sdta[0].DesignedCapacity;full=$fcc[0].FullChargedCapacity;cycles=$(if($cyc.Count -gt 0){$cyc[0].CycleCount}else{$null})}};
$o|ConvertTo-Json -Depth 4 -Compress
"""

_RAM_TYPES = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 27: "LPDDR", 28: "LPDDR2",
              29: "LPDDR3", 30: "LPDDR4", 34: "DDR5", 35: "LPDDR5"}
_VIRTUAL_GPU = re.compile(r"microsoft basic|remote|virtual|parsec|idd", re.I)


def _list(x):
    return x if isinstance(x, list) else ([x] if x else [])


def windows_from_ps(d, out, reasons):
    """Map PowerShell CIM JSON onto the report (pure, testable). No identifiers."""
    c = d.get("cpu") or {}
    if c.get("Name"):
        out["cpu_model"] = re.sub(r"\s+", " ", c["Name"]).strip()[:120]
    out["cpu_cores_physical"] = c.get("NumberOfCores") or out.get("cpu_cores_physical")
    if c.get("NumberOfLogicalProcessors"):
        out["cpu_cores_logical"] = c["NumberOfLogicalProcessors"]
    gpus = []
    for g in _list(d.get("gpu")):
        if g.get("Name") and not _VIRTUAL_GPU.search(g["Name"]):
            vram = round(g["AdapterRAM"] / 2 ** 30, 1) \
                if g.get("AdapterRAM") and 0 < g["AdapterRAM"] < 4_000_000_000 else None
            gpus.append({"name": g["Name"][:120], "vram_gb": vram, "temp_c": None})
    for g in nvidia_gpus():
        if not any("nvidia" in x["name"].lower() for x in gpus):
            gpus.append(g)
    out["gpus"] = gpus[:4]
    if not gpus:
        reasons["GPU"] = "Windows CIM did not report a GPU"
    s = d.get("sys") or {}
    model = " ".join(x for x in (s.get("Manufacturer"), s.get("Model")) if x)
    out["model"] = model[:120] or None
    if d.get("os"):
        out["os_release"] = str(d["os"])[:60]
    mods = _list(d.get("ram"))
    if mods:
        cap = sum((m.get("Capacity") or 0) for m in mods)
        if cap:
            out["ram_gb"] = round(cap / 2 ** 30, 1)
        out["ram_modules"] = len(mods)
        spd = max([(m.get("ConfiguredClockSpeed") or m.get("Speed") or 0) for m in mods] or [0])
        out["ram_speed_mhz"] = int(spd) or None
        out["ram_type"] = _RAM_TYPES.get(int(mods[0].get("SMBIOSMemoryType") or 0))
    disks = _list(d.get("disks"))
    if disks:
        sysid = str(d["sysdisk"]) if d.get("sysdisk") is not None else None
        k = next((x for x in disks if sysid is not None and str(x.get("Id")) == sysid), None) \
            or next((x for x in disks if x.get("Wear") is not None), None) or disks[0]
        bus, media = (k.get("Bus") or ""), (k.get("Media") or "")
        disk = {"name": (k.get("Name") or "")[:120] or None,
                "type": "nvme" if "NVMe" in bus else "hdd" if "HDD" in media else "ssd",
                "wear_percent": to_float(k.get("Wear")),
                "power_on_hours": to_float(k.get("POH")),
                "temp_c": to_float(k.get("Temp")),
                "errors": int(k.get("Err") or 0),
                "size_gb": round(k["Size"] / 1e9) if k.get("Size") else None,
                "health_status": k.get("Health")}
        sm = _list(d.get("smart"))
        if sm:
            pred = next((x for x in sm if x.get("PredictFailure")), sm[0])
            disk["smart_ok"] = not bool(pred.get("PredictFailure"))
            disk["smart_reason"] = str(pred.get("Reason") or "MSStorageDriver_FailurePredictStatus")[:80]
        out["disk"] = {k2: v for k2, v in disk.items() if v is not None}
        if out["disk"].get("wear_percent") is None and "smart_ok" not in out["disk"]:
            reasons["disk SMART/wear"] = ("Windows storage reliability counters were empty; "
                                          "try running as Administrator or install smartmontools")
    else:
        reasons["disk SMART/wear"] = "Get-PhysicalDisk returned no disks"
    for z in _list(d.get("thermal")):
        v = to_float(z.get("CurrentTemperature"))
        if v is not None and 0 < v / 10 - 273.15 < 125:
            out["cpu_temp_c"] = round(v / 10 - 273.15, 1)
            break
    if out.get("cpu_temp_c") is None:
        reasons["CPU temperature"] = "Windows thermal-zone ACPI sensor is not exposed on this machine"
    bat, info = d.get("bat") if isinstance(d.get("bat"), dict) else None, d.get("batinfo") or {}
    charge = to_float(info.get("EstimatedChargeRemaining"))
    health = cycles = None
    if bat:
        design, full = to_float(bat.get("design")), to_float(bat.get("full"))
        if design and full:
            health = round(full / design * 100, 1)
        cycles = int(bat["cycles"]) if bat.get("cycles") else None
    if charge is not None or health is not None:
        out["battery"] = {"charge_percent": charge, "health_percent": health,
                          "cycles": cycles,
                          "status": "charging" if info.get("BatteryStatus") == 2 else None}
    if health is None:
        reasons["battery health"] = ("Windows battery capacity counters (BatteryStaticData/"
                                     "BatteryFullChargedCapacity) were unavailable")
    return out


def collect_windows(out, reasons):
    enc = base64.b64encode(PS_SCRIPT.encode("utf-16-le")).decode()
    raw = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
               "Bypass", "-EncodedCommand", enc], 120)
    i = raw.find("{")
    d = {}
    if i >= 0:
        try:
            d = json.loads(raw[i:])
        except Exception:
            d = {}
    if not d:
        reasons["CPU model"] = "PowerShell/CIM deep read failed on this machine"
    windows_from_ps(d, out, reasons)
    smart, _ = smartctl_best((out.get("disk") or {}).get("name") or "")
    if smart:
        disk = out.get("disk") or {}
        for k, v in smart.items():
            if v is not None and k != "name" and disk.get(k) is None:
                disk[k] = v
        out["disk"] = disk
        reasons.pop("disk SMART/wear", None)
    return out


# ───────────────────────── macOS ─────────────────────────
def parse_ioreg_battery(xml):
    """`ioreg -r -n AppleSmartBattery -a` plist -> battery dict (from collectors.py)."""
    if not (xml or "").strip():
        return None
    try:
        data = plistlib.loads(xml.encode("utf-8"))
    except Exception:
        return None
    item = data[0] if isinstance(data, list) and data else data
    if not isinstance(item, dict):
        return None
    design = to_float(item.get("DesignCapacity"))
    full = to_float(item.get("AppleRawMaxCapacity")) or to_float(item.get("NominalChargeCapacity"))
    if not full:
        mx = to_float(item.get("MaxCapacity"))
        full = mx if mx and mx > 100 else None  # Apple Silicon reports a percentage here
    if not (design and full):
        return None
    cur = to_float(item.get("CurrentCapacity"))
    charge = round(cur / full * 100, 1) if cur and full and cur <= full * 1.05 else None
    cyc = to_float(item.get("CycleCount"))
    return {"charge_percent": charge, "health_percent": round(full / design * 100, 1),
            "cycles": int(cyc) if cyc and cyc > 0 else None,
            "status": "charging" if item.get("IsCharging") else None}


def collect_mac(out, reasons):
    brand = run(["sysctl", "-n", "machdep.cpu.brand_string"], 5).strip()
    hw = {}
    try:
        js = json.loads(run(["system_profiler", "-json", "SPHardwareDataType",
                             "SPDisplaysDataType"], 40) or "{}")
        hw = (js.get("SPHardwareDataType") or [{}])[0]
        gpus = []
        for g in js.get("SPDisplaysDataType", []):
            name = g.get("sppci_model") or g.get("_name")
            if not name:
                continue
            m = re.search(r"(\d+)\s*(GB|MB)",
                          str(g.get("spdisplays_vram") or g.get("spdisplays_vram_shared") or ""))
            vram = round(int(m.group(1)) / (1 if m.group(2) == "GB" else 1024), 1) if m else None
            gpus.append({"name": str(name)[:120], "vram_gb": vram, "temp_c": None})
        out["gpus"] = gpus[:4]
    except Exception:
        pass
    out["cpu_model"] = (brand or hw.get("chip_type") or hw.get("cpu_type") or "")[:120] or None
    phys = run(["sysctl", "-n", "hw.physicalcpu"], 5).strip()
    out["cpu_cores_physical"] = int(phys) if phys.isdigit() else None
    if hw.get("machine_name"):
        out["model"] = f"Apple {hw['machine_name']}"[:120]
    if not out["gpus"]:
        reasons["GPU"] = "system_profiler did not report a GPU"
    reasons["CPU temperature"] = "macOS does not expose CPU temperature without extra tools"
    disk = {}
    try:
        info = plistlib.loads(run(["diskutil", "info", "-plist", "/"], 15).encode("utf-8"))
        disk["name"] = (info.get("MediaName") or info.get("DeviceModel") or "")[:120] or None
        disk["type"] = "nvme" if info.get("SolidState") and "PCI" in str(info.get("BusProtocol", "")) \
            else "ssd" if info.get("SolidState") else "hdd"
        smart = str(info.get("SMARTStatus") or "")
        if smart.lower().startswith("verified"):
            disk["smart_ok"] = True
        elif smart.lower().startswith("fail"):
            disk["smart_ok"] = False
        if info.get("TotalSize"):
            disk["size_gb"] = round(info["TotalSize"] / 1e9)
    except Exception:
        pass
    smart, reason = smartctl_best(disk.get("name") or "")
    for k, v in smart.items():
        if v is not None and k != "name" and disk.get(k) is None:
            disk[k] = v
    out["disk"] = {k: v for k, v in disk.items() if v is not None} or None
    if not smart:
        reasons["disk SMART/wear"] = reason or "SMART wear needs smartmontools on macOS"
    out["battery"] = parse_ioreg_battery(
        run(["ioreg", "-r", "-n", "AppleSmartBattery", "-a"], 10))
    if out["battery"] is None:
        reasons["battery health"] = "ioreg did not report battery capacity (desktop Mac?)"
    return out


def collect():
    """Hardware summary only: no files, no serials, no usernames/hostnames."""
    disk_usage = shutil.disk_usage(os.path.expanduser("~"))
    out = {
        "scanner": "laptop-longevity-full-scanner", "version": AGENT_VERSION,
        "os": platform.system(), "os_release": platform.release()[:60],
        "arch": platform.machine()[:20], "model": None,
        "cpu_model": None, "cpu_cores_logical": os.cpu_count(),
        "cpu_cores_physical": None, "cpu_temp_c": None,
        "ram_gb": _ram_gb(), "ram_modules": None, "ram_type": None,
        "ram_speed_mhz": None, "gpus": [],
        "storage_total_gb": round(disk_usage.total / 1e9, 1),
        "storage_free_gb": round(disk_usage.free / 1e9, 1),
        "disk": None, "battery": None, "scanned_at": int(time.time()),
    }
    reasons = {}
    try:
        if sys.platform.startswith("linux"):
            collect_linux(out, reasons)
        elif sys.platform == "win32":
            collect_windows(out, reasons)
        elif sys.platform == "darwin":
            collect_mac(out, reasons)
        else:
            reasons["CPU model"] = f"deep collection is not implemented for {platform.system()}"
    except Exception:
        reasons.setdefault("CPU model", "deep collection failed on this machine")
    if not out["cpu_model"]:
        pc = platform.processor()
        out["cpu_model"] = pc[:120] if pc and not re.match(r"^(Intel64|AMD64|x86|i\d86)", pc) else None
        if not out["cpu_model"]:
            reasons.setdefault("CPU model", "the OS did not report a CPU model")
    battery = out["battery"] or {}
    checks = [
        ("CPU model", out["cpu_model"]), ("CPU temperature", out["cpu_temp_c"]),
        ("GPU", out["gpus"] or None),
        ("disk SMART/wear", (out["disk"] or {}).get("wear_percent")
         if (out["disk"] or {}).get("wear_percent") is not None
         else (out["disk"] or {}).get("smart_ok")),
        ("battery health", battery.get("health_percent")),
        ("battery charge", battery.get("charge_percent")),
    ]
    out["unavailable"] = [label for label, v in checks if v is None]
    out["unavailable_reasons"] = {label: reasons.get(label, "not reported by this system")
                                  for label in out["unavailable"]}
    out["measured"] = [k for k in ("cpu_model", "cpu_cores_logical", "cpu_cores_physical",
                                   "cpu_temp_c", "ram_gb", "gpus", "storage_total_gb",
                                   "storage_free_gb", "disk", "battery")
                       if out.get(k) not in (None, [], {})]
    return out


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



# ── Permission-based diagnostics: strict allowlist, read-only ──────────
# The website can only send a diagnostic category ID + explicit approval.
# It can never send a command. Fixed argv lists per OS, shell=False, no
# chaining, no admin/sudo, no personal files, no serials/hostnames/
# usernames, 10s timeout per command, 32KB total output cap, local log.
# Each category is a list of fixed commands run sequentially; the exact
# commands are shown in the website permission panel before approval.
def _ps(script):
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]

DIAGNOSTIC_CATEGORIES = ["system", "cpu", "ram", "gpu",
                         "storage", "smart", "battery", "temps"]
DIAGNOSTIC_ALIASES = {"os": "system", "memory": "ram", "disk": "storage"}

DIAGNOSTICS = {
  "linux": {
    "system": [["uname", "-srm"], ["uptime", "-p"],
               ["cat", "/sys/class/dmi/id/sys_vendor"],
               ["cat", "/sys/class/dmi/id/product_name"]],
    "cpu": [["lscpu"], ["cat", "/proc/loadavg"]],
    "ram": [["free", "-h"]],
    "gpu": [["lspci"]],
    "storage": [["df", "-h", "/"],
                ["lsblk", "-d", "-o", "NAME,SIZE,TYPE,ROTA,MODEL"]],
    "smart": [["smartctl", "--scan"]],
    "battery": [["upower", "-e"]],
    "temps": [["sensors"]],
  },
  "windows": {
    "system": [_ps("Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer,Model | Format-List"),
               _ps("Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,LastBootUpTime | Format-List")],
    "cpu": [_ps("Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,LoadPercentage | Format-List")],
    "ram": [_ps("Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,Speed,Manufacturer | Format-List")],
    "gpu": [_ps("Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion | Format-List")],
    "storage": [_ps("Get-PhysicalDisk | Select-Object FriendlyName,MediaType,Size,HealthStatus | Format-List")],
    "smart": [_ps("Get-CimInstance -Namespace root/wmi -Class MSStorageDriver_FailurePredictStatus | Select-Object PredictFailure,Reason | Format-List"),
              _ps("Get-PhysicalDisk | Get-StorageReliabilityCounter | Select-Object Wear,PowerOnHours,Temperature | Format-List")],
    "battery": [_ps("Get-CimInstance Win32_Battery | Select-Object Name,EstimatedChargeRemaining,BatteryStatus | Format-List")],
    "temps": [_ps("Get-CimInstance -Namespace root/wmi -Class MSAcpi_ThermalZoneTemperature | Select-Object CurrentTemperature | Format-List")],
  },
  "macos": {
    "system": [["sw_vers"], ["sysctl", "-n", "hw.model"], ["uptime"]],
    "cpu": [["sysctl", "-n", "machdep.cpu.brand_string"],
            ["sysctl", "-n", "hw.physicalcpu"],
            ["sysctl", "-n", "hw.logicalcpu"],
            ["sysctl", "-n", "vm.loadavg"]],
    "ram": [["vm_stat"], ["sysctl", "-n", "hw.memsize"]],
    "gpu": [["system_profiler", "SPDisplaysDataType"]],
    "storage": [["df", "-h", "/"]],
    "smart": [["system_profiler", "SPStorageDataType"]],
    "battery": [["system_profiler", "SPPowerDataType"]],
    "temps": [["pmset", "-g", "therm"]],
  },
}
DIAG_LOG = []  # local only, never uploaded
_PERMISSION_RE = re.compile(
    r"permission denied|operation not permitted|access (is )?denied|"
    r"requires? (root|administrator|admin|sudo)|not authorized", re.I)


def _os_key():
    return {"linux": "linux", "windows": "windows", "darwin": "macos"}.get(platform.system().lower())


def diagnostic_commands(diag_id, os_key=None):
    """Fixed argv list for a category (aliases resolved), or None."""
    canonical = DIAGNOSTIC_ALIASES.get(diag_id, diag_id)
    return DIAGNOSTICS.get(os_key or _os_key() or "", {}).get(canonical)


def run_diagnostic(diag_id, approved, runner=None):
    canonical = DIAGNOSTIC_ALIASES.get(diag_id, diag_id)
    if approved is not True:
        return {"status": "permission-denied", "id": canonical,
                "detail": "explicit user approval required before execution"}
    if OPERATIONS.revoked:
        return {"status": "permission-denied", "id": canonical,
                "detail": "session revoked; restart the scanner for a new token"}
    commands = diagnostic_commands(canonical)
    if not commands:
        return {"status": "unavailable", "id": canonical,
                "detail": "diagnostic not in allowlist for this OS"}
    display = "\n".join(" ".join(argv) for argv in commands)
    print(f"Diagnostic approved by user: {canonical}: {display}")  # local log
    DIAG_LOG.append({"id": canonical, "command": display, "at": int(time.time())})
    env = {"PATH": os.environ.get("PATH", "")}
    for k in ("SystemRoot", "WINDIR"):  # PowerShell needs these on Windows
        if os.environ.get(k):
            env[k] = os.environ[k]
    sections, failures = [], []
    for argv in commands:
        if OPERATIONS.revoked:
            return {"status": "permission-denied", "id": canonical,
                    "command": display,
                    "detail": "stopped: permission was revoked"}
        try:
            if runner is None:
                r = _managed_run(argv, timeout=10,
                                 cwd=os.path.expanduser("~"), env=env)
            else:  # injected runner (tests)
                r = runner(argv, shell=False, capture_output=True, text=True, timeout=10,
                           cwd=os.path.expanduser("~"), env=env)
        except PermissionError:
            return {"status": "permission-denied", "id": canonical,
                    "command": display,
                    "detail": "stopped: permission was revoked"}
        except FileNotFoundError:
            failures.append(("unavailable", f"{argv[0]} is not installed on this device"))
            continue
        except subprocess.TimeoutExpired:
            failures.append(("unavailable", f"{argv[0]} timed out after 10 seconds"))
            continue
        if OPERATIONS.revoked:  # killed by revoke: not a command failure
            return {"status": "permission-denied", "id": canonical,
                    "command": display,
                    "detail": "stopped: permission was revoked"}
        if r.returncode != 0:
            detail = (r.stderr or r.stdout or "command failed").strip()[:500]
            kind = "permission-denied" if _PERMISSION_RE.search(detail) else "unavailable"
            failures.append((kind, detail))
            continue
        if OPERATIONS.revoked:
            return {"status": "permission-denied", "id": canonical,
                    "command": display,
                    "detail": "stopped: permission was revoked"}
        sections.append(f"$ {' '.join(argv)}\n{(r.stdout or '').strip()}")
    if sections:
        return {"status": "measured", "id": canonical, "command": display,
                "output": "\n\n".join(sections)[:32768],
                **({"detail": "; ".join(d for _, d in failures)[:500]} if failures else {})}
    if failures and all(kind == "permission-denied" for kind, _ in failures):
        return {"status": "permission-denied", "id": canonical, "command": display,
                "detail": "; ".join(d for _, d in failures)[:500]}
    return {"status": "unavailable", "id": canonical, "command": display,
            "detail": "; ".join(d for _, d in failures)[:500] or "no output"}


# ── Agent session lifecycle: idle auto-exit + tracked temp cleanup ──────
class AgentSession:
    """One local-agent session.

    Owns a private temp directory (system temp, app-prefixed) and tracks
    every path created inside it; cleanup removes only tracked paths and
    that directory, never anything outside it. Idle = no authenticated
    activity (diagnostic/scan/shutdown); unauthenticated /health probes
    deliberately do not reset the idle clock.
    """

    def __init__(self, idle_timeout=IDLE_TIMEOUT_SECONDS, clock=time.monotonic):
        self.idle_timeout = idle_timeout
        self._clock = clock
        self._last_activity = clock()
        self._lock = threading.Lock()
        self.temp_dir = tempfile.mkdtemp(prefix="laptop-longevity-agent-")
        self._tracked = []

    def touch(self):
        with self._lock:
            self._last_activity = self._clock()

    def expired(self):
        with self._lock:
            return self._clock() - self._last_activity >= self.idle_timeout

    def register_temp(self, path):
        """Track a path for cleanup; refuse anything outside our temp dir."""
        real = os.path.realpath(path)
        if real != self.temp_dir and not real.startswith(self.temp_dir + os.sep):
            raise ValueError("refusing to track a path outside the agent temp dir")
        with self._lock:
            self._tracked.append(real)
        return real

    def cleanup(self):
        with self._lock:
            tracked, self._tracked = self._tracked, []
        for path in tracked:
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path, ignore_errors=True)
                elif os.path.lexists(path):
                    os.remove(path)
            except OSError:
                pass
        # Only ever remove our own prefixed temp directory.
        if os.path.basename(self.temp_dir).startswith("laptop-longevity-agent-"):
            shutil.rmtree(self.temp_dir, ignore_errors=True)


SESSION = None  # created by main() / lazily by the handler


def get_session():
    global SESSION
    if SESSION is None:
        SESSION = AgentSession()
    return SESSION


def health_payload():
    """Liveness only: version + capabilities, NO hardware data, no token."""
    return {"ok": True, "scanner": "laptop-longevity-full-scanner",
            "agent": AGENT_NAME, "version": AGENT_VERSION,
            "capabilities": list(CAPABILITIES),
            "diagnostic_categories": list(DIAGNOSTIC_CATEGORIES),
            "pairing_required": True,
            "protocol_scheme": PROTOCOL_SCHEME,
            "auto_pair_pending": AUTO_PAIR.pending,
            "idle_timeout_seconds": IDLE_TIMEOUT_SECONDS}


def _shutdown_server(server):
    try:
        get_session().cleanup()
    finally:
        server.shutdown()


def idle_watchdog(server, session, poll_seconds=5):
    while not session.expired():
        time.sleep(min(poll_seconds, max(0.05, session.idle_timeout / 10)))
    print("Idle timeout reached; agent exiting and cleaning up.")
    _shutdown_server(server)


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
        if self.path == "/health":  # no token, no hardware data, just liveness
            self._send(200, health_payload(), origin)
        else:
            self._send(404, {"detail": "not found"}, origin)

    def do_POST(self):
        origin = self._guard()
        if origin is None: return
        if self.path not in ("/scan", "/diagnostic", "/shutdown", "/pair", "/register-nonce"):
            self._send(404, {"detail": "not found"}, origin); return
        # /register-nonce is the local second-instance forward: no Origin,
        # loopback Host already enforced, and it only stores a nonce the
        # website generated -- pairing still needs an allowed origin.
        if self.path == "/register-nonce" and origin:
            self._send(403, {"detail": "local forward only"}, origin); return
        # The website fetch always sends an Origin; requiring an allowed one
        # (not merely rejecting a disallowed one) blocks CSRF/simple-form and
        # non-browser callers that omit it.
        if not origin and self.path != "/register-nonce":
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
        try: payload = json.loads(body or b"{}")
        except ValueError: payload = {}
        if not isinstance(payload, dict): payload = {}
        if self.path == "/register-nonce":
            if self.headers.get("x-local-forward") != "1":
                self._send(403, {"detail": "local forward only"}, origin); return
            ok = AUTO_PAIR.register(str(payload.get("nonce") or ""))
            self._send(200 if ok else 400, {"ok": ok}, origin); return
        if self.path == "/pair":
            ok, reason = AUTO_PAIR.claim(str(payload.get("nonce") or ""))
            if not ok:
                self._send(409, {"detail": reason}, origin); return
            get_session().touch()
            self._send(200, {"ok": True, "token": TOKEN}, origin); return
        if self.path == "/shutdown":
            ok, reason = PAIRING.verify_for_shutdown(
                self.headers.get("x-pairing-token") or "")
            if not ok:
                self._send(401, {"detail": reason}, origin); return
            get_session().touch()
            # Revoke first: kill any running diagnostic/scan subprocess,
            # block new operations, invalidate the token/session. Only
            # then acknowledge and stop the server.
            revoke_session()
            self._send(200, {"ok": True, "shutting_down": True,
                             "session_revoked": True}, origin)
            threading.Timer(0.1, _shutdown_server, args=(self.server,)).start()
            return
        if self.path == "/diagnostic":
            ok, reason = PAIRING.verify(self.headers.get("x-pairing-token") or "")
            if not ok:
                self._send(401, {"detail": reason}, origin); return
            get_session().touch()
            result = run_diagnostic(str(payload.get("id") or ""), payload.get("approved"))
            self._send(200 if result["status"] != "permission-denied" else 403, result, origin); return
        ok, reason = PAIRING.consume(self.headers.get("x-pairing-token") or "")
        if not ok:
            self._send(401, {"detail": reason}, origin); return
        get_session().touch()
        print("Scan requested from the website and approved by your token. Scanning…")
        self._send(200, collect(), origin)


def main():
    global SESSION
    ap = argparse.ArgumentParser(description="Laptop Longevity Full Scanner")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--idle-timeout", type=int, default=IDLE_TIMEOUT_SECONDS,
                    help="exit after this many seconds without authenticated activity")
    ap.add_argument("url", nargs="?", default="",
                    help="laptop-longevity://start?nonce=... from the website")
    ap.add_argument("--open-site", action="store_true",
                    help="open the website with the token in the URL fragment")
    ap.add_argument("--site", default=SITE_URL)
    ap.add_argument("--self-test", action="store_true",
                    help="collect once, print fields + unavailable reasons, exit (no server, no upload)")
    args = ap.parse_args()
    if args.self_test:
        report = collect()
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print("Self-test only: no server started, nothing uploaded.", flush=True)
        return
    nonce = parse_protocol_url(args.url)
    if nonce:
        AUTO_PAIR.register(nonce)
    SESSION = AgentSession(idle_timeout=max(1, args.idle_timeout))
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        # Already running: forward the website nonce to it and exit, so
        # clicking Scan again still auto-pairs with the running agent.
        if nonce and forward_nonce(args.port, nonce):
            print("Agent already running; auto-pairing handed to it.")
            return
        if args.open_site:
            webbrowser.open(args.site)
            return
        raise
    threading.Thread(target=idle_watchdog, args=(server, SESSION), daemon=True).start()
    print("Laptop Longevity Local Agent is running on this computer only.", flush=True)
    if AUTO_PAIR.pending:
        print("Auto-pairing ready: return to the website tab.", flush=True)
    print(f"Manual fallback token (only if auto-pairing fails): {TOKEN}", flush=True)
    if args.open_site:
        # Fragment is never sent to the server; the page reads + clears it.
        threading.Timer(0.3, webbrowser.open,
                        args=(args.site.rstrip("/") + "/#agent-token=" + TOKEN,)).start()
    print(f"Token is single-use for the scan and expires in {TOKEN_TTL_SECONDS // 60} minutes. "
          "Restart the agent to get a new one.", flush=True)
    print(f"The agent exits by itself after {SESSION.idle_timeout // 60} idle minutes, "
          "when you revoke permission on the website, or with Ctrl+C.", flush=True)
    print("Nothing is uploaded by this program. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        SESSION.cleanup()
        server.server_close()


if __name__ == "__main__":
    main()
