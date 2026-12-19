#!/usr/bin/env python3
"""Laptop Longevity Full Scanner (standalone, standard library only).

You launch this yourself. It binds ONLY to 127.0.0.1, prints a one-time
pairing token, and serves a single scan endpoint to the Laptop Longevity
website when you paste that token there. It never uploads anything by
itself and never reads personal files, passwords, keys, serial numbers,
hostnames, or usernames. Stop it any time with Ctrl+C.

Hardware reading logic is ported from the project's collectors.py into
this single stdlib-only file, because visitors download only this script.
Every value is measured from this machine or reported as unavailable with
a reason -- nothing is invented. Windows/macOS paths are written from the
same collectors logic but must be verified on real machines.
"""
import argparse, base64, hmac, json, os, platform, plistlib, re, secrets
import shlex, shutil, subprocess, sys, threading, time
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


    def verify(self, candidate):
        with self._lock:
            if self._used: return False, "pairing token already used"
            if self._clock() >= self._expires_at: return False, "pairing token expired"
            if not candidate or not hmac.compare_digest(candidate, self.value):
                return False, "invalid pairing token"
            return True, ""

PAIRING = PairingToken()
TOKEN = PAIRING.value  # printed once at launch; burned on first valid use


# ───────────────────────── small helpers (from collectors.py) ─────────────────────────
def run(cmd, timeout=15):
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout).stdout or ""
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
        "scanner": "laptop-longevity-full-scanner", "version": "2.0",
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
# The website can only send a diagnostic ID + explicit approval. It can
# never send a command. Fixed argv per OS, shell=False, no chaining, no
# admin, no personal files, 10s timeout, 32KB output cap, local log only.
DIAGNOSTICS = {
  "linux": {
    "cpu": ["lscpu"], "memory": ["free", "-h"], "disk": ["df", "-h", "/"],
    "battery": ["upower", "-e"], "gpu": ["lspci"], "os": ["uname", "-a"]},
  "windows": {
    "cpu": ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors | Format-List"],
    "memory": ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,Speed,Manufacturer | Format-List"],
    "disk": ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-PhysicalDisk | Select-Object FriendlyName,MediaType,Size,HealthStatus | Format-List"],
    "battery": ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-CimInstance Win32_Battery | Select-Object Name,EstimatedChargeRemaining,BatteryStatus | Format-List"],
    "gpu": ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion | Format-List"],
    "os": ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,OSArchitecture | Format-List"]},
  "macos": {
    "cpu": ["sysctl", "-n", "machdep.cpu.brand_string"], "memory": ["vm_stat"],
    "disk": ["df", "-h", "/"], "battery": ["system_profiler", "SPPowerDataType"],
    "gpu": ["system_profiler", "SPDisplaysDataType"], "os": ["sw_vers"]},
}
DIAG_LOG = []  # local only, never uploaded

def _os_key():
    return {"linux": "linux", "windows": "windows", "darwin": "macos"}.get(platform.system().lower())

def run_diagnostic(diag_id, approved, runner=subprocess.run):
    if approved is not True:
        return {"status": "permission-denied", "id": diag_id,
                "detail": "explicit user approval required before execution"}
    argv = DIAGNOSTICS.get(_os_key() or "", {}).get(diag_id)
    if not argv:
        return {"status": "unavailable", "id": diag_id,
                "detail": "diagnostic not in allowlist for this OS"}
    print(f"Diagnostic approved by user: {' '.join(argv)}")  # local log
    DIAG_LOG.append({"id": diag_id, "command": " ".join(argv), "at": int(time.time())})
    try:
        r = runner(argv, shell=False, capture_output=True, text=True, timeout=10,
                   cwd=os.path.expanduser("~"), env={"PATH": os.environ.get("PATH", "")})
    except FileNotFoundError:
        return {"status": "unavailable", "id": diag_id, "command": " ".join(argv),
                "detail": "tool not installed on this device"}
    except subprocess.TimeoutExpired:
        return {"status": "unavailable", "id": diag_id, "command": " ".join(argv),
                "detail": "timed out after 10 seconds"}
    out = (r.stdout or "")[:32768]
    if r.returncode != 0:
        return {"status": "unavailable", "id": diag_id, "command": " ".join(argv),
                "detail": (r.stderr or "command failed")[:500]}
    return {"status": "measured", "id": diag_id, "command": " ".join(argv), "output": out}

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
        if self.path not in ("/scan", "/diagnostic"):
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
        if self.path == "/diagnostic":
            ok, reason = PAIRING.verify(self.headers.get("x-pairing-token") or "")
            if not ok:
                self._send(401, {"detail": reason}, origin); return
            try: payload = json.loads(body or b"{}")
            except ValueError: payload = {}
            result = run_diagnostic(str(payload.get("id") or ""), payload.get("approved"))
            self._send(200 if result["status"] != "permission-denied" else 403, result, origin); return
        ok, reason = PAIRING.consume(self.headers.get("x-pairing-token") or "")
        if not ok:
            self._send(401, {"detail": reason}, origin); return
        print("Scan requested from the website and approved by your token. Scanning…")
        self._send(200, collect(), origin)


def main():
    ap = argparse.ArgumentParser(description="Laptop Longevity Full Scanner")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--self-test", action="store_true",
                    help="collect once, print fields + unavailable reasons, exit (no server, no upload)")
    args = ap.parse_args()
    if args.self_test:
        report = collect()
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print("Self-test only: no server started, nothing uploaded.", flush=True)
        return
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
