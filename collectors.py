"""collectors.py - reads REAL hardware data from the machine that runs the server.

  Windows : PowerShell/CIM + powercfg /batteryreport (+ smartctl, nvidia-smi if present)
  Linux   : /sys + /proc (battery, DMI, thermal), lspci, smartctl, nvidia-smi
  macOS   : sysctl, system_profiler, ioreg, diskutil

Contract: every reader returns None / omits the key when it cannot read a value.
Nothing is invented here; guessing (if any) happens later in the engine and is
labelled as an estimate in the UI.
"""
import os
import re
import sys
import json
import shlex
import base64
import shutil
import hashlib
import platform
import plistlib
import tempfile
import subprocess
import time
import datetime as dt
from typing import Optional, Tuple

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

from parsers import parse_battery_report, decode, parse_report_date

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
PORTABLE_CHASSIS = {8, 9, 10, 14, 30, 31, 32}      # SMBIOS chassis types of portable computers
VIRTUAL_GPU = re.compile(r"Microsoft Basic|Remote Display|Virtual|Parsec|Hyper-V|VMware|VirtualBox|Citrix|Meta |Indirect", re.I)


# ───────────────────────── small helpers ─────────────────────────
def run(cmd, timeout: int = 30) -> str:
    """Run a command (no shell). Returns stdout or '' on any failure."""
    try:
        kw = {"creationflags": 0x08000000} if IS_WIN else {}      # CREATE_NO_WINDOW
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="ignore", timeout=timeout, **kw)
        return r.stdout or ""
    except Exception:
        return ""


def read_file(path: str) -> Optional[str]:
    try:
        with open(path, "r", errors="ignore") as f:
            return f.read().strip()
    except Exception:
        return None


def to_float(x) -> Optional[float]:
    try:
        return float(str(x).strip().replace(",", ""))
    except (ValueError, TypeError):
        return None


def is_admin() -> bool:
    try:
        if IS_WIN:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return os.geteuid() == 0
    except Exception:
        return False


def sysdrive() -> str:
    return (os.environ.get("SystemDrive", "C:") + "\\") if IS_WIN else os.path.abspath(os.sep)


def hash_id(raw: Optional[str]) -> Optional[str]:
    """Stable anonymous device id: the raw hardware UUID never leaves this function."""
    if not raw or raw.strip().lower() in ("", "none", "unknown", "ffffffff-ffff-ffff-ffff-ffffffffffff"):
        return None
    return hashlib.sha256(("llm|" + raw.strip().lower()).encode()).hexdigest()[:16]


def _L(x):
    return x if isinstance(x, list) else ([x] if x not in (None, "") else [])


# ───────────────────────── cross-platform (psutil) ─────────────────────────
def base_specs() -> dict:
    out = {"gpus": [], "vram_gb": 0, "os": f"{platform.system()} {platform.release()}"}
    if not psutil:
        return out
    try:
        vm = psutil.virtual_memory()
        out["ram_gb"] = round(vm.total / 2 ** 30, 1)
        out["ram_avail_gb"] = round(vm.available / 2 ** 30, 1)
    except Exception:
        pass
    try:
        out["cores"] = psutil.cpu_count(logical=True)
        out["cores_physical"] = psutil.cpu_count(logical=False)
    except Exception:
        pass
    fq = None
    try:
        fq = psutil.cpu_freq()
        if fq and fq.max:
            out["ghz"] = round(fq.max / 1000, 2)
    except Exception:
        pass
    try:
        du = psutil.disk_usage(sysdrive())
        out["free_pct"] = round(du.free / du.total * 100, 1)
        out["disk_total_gb"] = round(du.total / 2 ** 30)
    except Exception:
        pass
    try:
        out["uptime_h"] = round((time.time() - psutil.boot_time()) / 3600, 1)
    except Exception:
        pass
    live = {}
    try:
        live["cpu_percent"] = round(psutil.cpu_percent(interval=0.5), 1)
    except Exception:
        pass
    try:
        if fq and fq.current:
            live["cpu_freq_ghz"] = round(fq.current / 1000, 2)
    except Exception:
        pass
    try:
        b = psutil.sensors_battery()
        if b is not None:
            live["battery_percent"] = round(b.percent, 1)
            live["plugged"] = bool(b.power_plugged)
            out["has_battery_hint"] = True
    except Exception:
        pass
    try:
        io = psutil.disk_io_counters()
        if io is not None:
            live["disk_read_gb"] = round(io.read_bytes / 2 ** 30, 2)
            live["disk_write_gb"] = round(io.write_bytes / 2 ** 30, 2)
    except Exception:
        pass
    if live:
        out["live"] = live
    out.update(read_temps())
    return out


def read_temps() -> dict:
    """Real sensors exposed by the OS (Linux hwmon). Never invented."""
    out = {}
    try:
        temps = psutil.sensors_temperatures() or {}
    except Exception:
        temps = {}
    for pref in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "cpu-thermal", "acpitz"):
        vals = [e.current for e in temps.get(pref, []) if e.current and 0 < e.current < 125]
        if vals:
            out["thermal_zone_c"] = round(max(vals), 1)
            out["thermal_zone_src"] = f"sensor:{pref}"
            break
    vals = [e.current for e in temps.get("nvme", []) if e.current and 0 < e.current < 125]
    if vals:
        out["disk_temp_c"] = round(max(vals), 1)
    return out


def nvidia_smi() -> list:
    """Real GPU name / VRAM / temperature from the NVIDIA driver when present."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    out = run([exe, "--query-gpu=name,memory.total,temperature.gpu", "--format=csv,noheader,nounits"], 15)
    gpus = []
    for line in out.strip().splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) >= 3 and parts[0]:
            mem, tmp = to_float(parts[1]), to_float(parts[2])
            gpus.append({"name": parts[0], "vram_gb": round(mem / 1024, 1) if mem else None,
                         "temp_c": tmp if tmp and 0 < tmp < 125 else None})
    return gpus


def apply_nvidia(spec: dict):
    ng = nvidia_smi()
    if not ng:
        return
    if not any(re.search("nvidia|geforce|rtx|gtx", g, re.I) for g in spec.get("gpus", [])):
        spec["gpus"] = list(spec.get("gpus", [])) + [g["name"] for g in ng]
    vr = [g["vram_gb"] for g in ng if g["vram_gb"]]
    if vr:
        spec["vram_gb"] = max(spec.get("vram_gb") or 0, max(vr))
    tp = [g["temp_c"] for g in ng if g["temp_c"]]
    if tp:
        spec["gpu_temp_c"] = max(tp)


# ───────────────────────── smartctl (optional, cross-platform) ─────────────────────────
def parse_smartctl_json(js: dict) -> dict:
    """Normalise `smartctl -a -j` output (NVMe + SATA SSD/HDD) into our disk dict."""
    if not isinstance(js, dict):
        return {}
    d = {}
    dev = js.get("device") or {}
    d["name"] = js.get("model_name")
    rot = js.get("rotation_rate")
    if dev.get("type") == "nvme" or js.get("nvme_smart_health_information_log"):
        d["type"] = "nvme"
    elif isinstance(rot, int) and rot > 0:
        d["type"] = "hdd"
    elif js.get("model_name"):
        d["type"] = "ssd"
    if js.get("user_capacity", {}).get("bytes"):
        d["size_gb"] = round(js["user_capacity"]["bytes"] / 1e9)
    pot = (js.get("power_on_time") or {}).get("hours")
    if pot is not None:
        d["poh"] = pot
    t = (js.get("temperature") or {}).get("current")
    if t is not None and 0 < t < 125:
        d["temp"] = t
    ss = js.get("smart_status")
    if isinstance(ss, dict) and ss.get("passed") is not None:
        d["smart_predict"] = (not ss["passed"])
        d["smart_reason"] = "smartctl overall-health"
    nv = js.get("nvme_smart_health_information_log")
    if nv:
        if nv.get("percentage_used") is not None:
            d["wear"] = float(nv["percentage_used"])
        if nv.get("data_units_written") is not None:
            d["written_tb"] = round(nv["data_units_written"] * 512000 / 1e12, 2)   # 1 unit = 1000 x 512 B
        if nv.get("power_on_hours") is not None:
            d["poh"] = nv["power_on_hours"]
        if nv.get("temperature") is not None and 0 < nv["temperature"] < 125:
            d["temp"] = nv["temperature"]
        d["errors"] = int(nv.get("media_errors") or 0)
        if nv.get("available_spare") is not None:
            d["spare_pct"] = nv["available_spare"]
        if nv.get("critical_warning"):
            d["smart_predict"] = True
            d["smart_reason"] = f"NVMe critical_warning={nv['critical_warning']}"
        return {k: v for k, v in d.items() if v is not None}
    table = (js.get("ata_smart_attributes") or {}).get("table") or []
    by_id = {a.get("id"): a for a in table if isinstance(a, dict)}
    for aid in (177, 231, 233, 202, 169, 245):          # normalized value = % life remaining
        a = by_id.get(aid)
        if a and a.get("value") is not None and 0 < a["value"] <= 100:
            d["wear"] = float(100 - a["value"])
            break
    a = by_id.get(241)
    if a and "lba" in (a.get("name") or "").lower():
        bs = js.get("logical_block_size") or 512
        raw = (a.get("raw") or {}).get("value")
        if raw:
            tb = raw * bs / 1e12
            if 0 < tb < 5000:
                d["written_tb"] = round(tb, 2)
    errs = 0
    for aid in (5, 197, 198):
        a = by_id.get(aid)
        if a:
            errs += int((a.get("raw") or {}).get("value") or 0)
    d["errors"] = errs
    return {k: v for k, v in d.items() if v is not None}


def smartctl_best(hint: str = "", device: Optional[str] = None) -> dict:
    """Run smartctl (if installed) and return the normalised dict of the best-matching drive."""
    exe = shutil.which("smartctl")
    if not exe:
        return {}
    devs = []
    if device:
        devs.append(device)
    else:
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
        if hint_l and info.get("name") and (info["name"].lower() in hint_l or hint_l in info["name"].lower()):
            return info
    return best


# ───────────────────────── Windows ─────────────────────────
PS_SCRIPT = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='SilentlyContinue'; $o=@{};
$o.cpu=Get-CimInstance Win32_Processor|Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed;
$o.gpu=@(Get-CimInstance Win32_VideoController|Select-Object Name,AdapterRAM,DriverVersion);
$o.gpumem=@(Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0*' | Where-Object { $_.'HardwareInformation.qwMemorySize' } | ForEach-Object { [pscustomobject]@{Name=$_.DriverDesc;Mem=[int64]$_.'HardwareInformation.qwMemorySize'} });
$b=Get-CimInstance Win32_BIOS; if($b.ReleaseDate){$o.bios=$b.ReleaseDate.ToString('yyyy-MM-dd')};
$o.sys=Get-CimInstance Win32_ComputerSystem|Select-Object Manufacturer,Model;
$o.uuid=(Get-CimInstance Win32_ComputerSystemProduct).UUID;
$os=Get-CimInstance Win32_OperatingSystem; $o.os=$os.Caption; if($os.InstallDate){$o.osinstall=$os.InstallDate.ToString('yyyy-MM-dd')};
$o.chassis=@((Get-CimInstance Win32_SystemEnclosure).ChassisTypes);
$o.ram=@(Get-CimInstance Win32_PhysicalMemory|Select-Object Capacity,Speed,ConfiguredClockSpeed,SMBIOSMemoryType);
$sd=$null; try{$sd=(Get-Partition -DriveLetter ($env:SystemDrive.TrimEnd(':')) | Get-Disk).Number}catch{}; $o.sysdisk=$sd;
$o.disks=@(Get-PhysicalDisk|ForEach-Object{$r=$_|Get-StorageReliabilityCounter;[pscustomobject]@{Id=[string]$_.DeviceId;Name=$_.FriendlyName;Media=[string]$_.MediaType;Bus=[string]$_.BusType;Size=$_.Size;Health=[string]$_.HealthStatus;Wear=$r.Wear;POH=$r.PowerOnHours;Temp=$r.Temperature;Err=([int64]$r.ReadErrorsTotal+[int64]$r.WriteErrorsTotal)}});
$o.smart=@(Get-CimInstance -Namespace root/wmi -Class MSStorageDriver_FailurePredictStatus|Select-Object PredictFailure,Reason,InstanceName);
$o.drive=@(Get-CimInstance Win32_DiskDrive|Select-Object Model,Status,MediaType);
$o.thermal=@(Get-CimInstance -Namespace root/wmi -Class MSAcpi_ThermalZoneTemperature|Select-Object CurrentTemperature,InstanceName);
$o.tz2=@(Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation|Select-Object Name,Temperature);
$sdta=@(Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData); $fcc=@(Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity); $cyc=@(Get-CimInstance -Namespace root/wmi -ClassName BatteryCycleCount);
if($sdta.Count -gt 0 -and $fcc.Count -gt 0){$o.bat=@{design=$sdta[0].DesignedCapacity;full=$fcc[0].FullChargedCapacity;cycles=$(if($cyc.Count -gt 0){$cyc[0].CycleCount}else{$null})}};
$o|ConvertTo-Json -Depth 4 -Compress
"""

_RAM_TYPES = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 27: "LPDDR", 28: "LPDDR2", 29: "LPDDR3",
              30: "LPDDR4", 34: "DDR5", 35: "LPDDR5"}


def ps_json(script: str, timeout: int = 120) -> dict:
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-EncodedCommand", enc], timeout)
    i = out.find("{")
    if i < 0:
        return {}
    try:
        return json.loads(out[i:])
    except Exception:
        return {}


def windows_spec_from_ps(d: dict, spec: dict) -> dict:
    """Map the PowerShell JSON onto our spec dict (pure, testable)."""
    c = d.get("cpu") or {}
    if c.get("Name"):
        spec["cpu"] = re.sub(r"\s+", " ", c["Name"]).strip()
        spec["cores"] = c.get("NumberOfLogicalProcessors") or spec.get("cores")
        spec["cores_physical"] = c.get("NumberOfCores") or spec.get("cores_physical")
        if c.get("MaxClockSpeed"):
            spec["ghz"] = round(c["MaxClockSpeed"] / 1000, 2)
    gpus = [g for g in _L(d.get("gpu")) if g.get("Name") and not VIRTUAL_GPU.search(g["Name"])]
    if gpus:
        spec["gpus"] = [g["Name"] for g in gpus]
        reg = {m.get("Name"): m.get("Mem") for m in _L(d.get("gpumem")) if m.get("Mem")}
        vram = []
        for g in gpus:
            if reg.get(g["Name"]):
                vram.append(reg[g["Name"]] / 2 ** 30)
            elif g.get("AdapterRAM") and 0 < g["AdapterRAM"] < 4_000_000_000:   # uint32 field caps at 4 GB
                vram.append(g["AdapterRAM"] / 2 ** 30)
        spec["vram_gb"] = round(max(vram), 1) if vram else 0
    if d.get("bios"):
        spec["bios_iso"] = d["bios"]
    if d.get("osinstall"):
        spec["os_install_iso"] = d["osinstall"]
    s = d.get("sys") or {}
    model = " ".join(x for x in (s.get("Manufacturer"), s.get("Model")) if x)
    if model:
        spec["model"] = model
    if d.get("os"):
        spec["os"] = d["os"]
    if d.get("uuid"):
        spec["device_raw_id"] = d["uuid"]
    ch = [int(x) for x in _L(d.get("chassis")) if str(x).isdigit()]
    if ch:
        spec["is_portable"] = any(x in PORTABLE_CHASSIS for x in ch)
    mods = _L(d.get("ram"))
    if mods:
        cap = sum((m.get("Capacity") or 0) for m in mods)
        if cap:
            spec["ram_gb"] = round(cap / 2 ** 30, 1)
        spd = max([(m.get("ConfiguredClockSpeed") or m.get("Speed") or 0) for m in mods] or [0])
        spec["ram_modules"] = len(mods)
        if spd:
            spec["ram_speed"] = int(spd)
        t = _RAM_TYPES.get(int(mods[0].get("SMBIOSMemoryType") or 0))
        if t:
            spec["ram_type"] = t
    disks = _L(d.get("disks"))
    if disks:
        sysid = str(d.get("sysdisk")) if d.get("sysdisk") is not None else None
        k = next((x for x in disks if sysid is not None and str(x.get("Id")) == sysid), None) \
            or next((x for x in disks if x.get("Wear") is not None), None) or disks[0]
        bus, media = (k.get("Bus") or ""), (k.get("Media") or "")
        t = "nvme" if "NVMe" in bus else "hdd" if "HDD" in media else "ssd"
        spec["disk"] = {"name": k.get("Name"), "type": t, "wear": k.get("Wear"), "poh": k.get("POH"),
                        "temp": k.get("Temp"), "errors": k.get("Err") or 0,
                        "size_gb": round(k["Size"] / 1e9) if k.get("Size") else None,
                        "health": k.get("Health")}
    sm = _L(d.get("smart"))
    if sm:
        pred = next((x for x in sm if x.get("PredictFailure")), sm[0])
        spec["disk"] = spec.get("disk") or {}
        spec["disk"]["smart_predict"] = bool(pred.get("PredictFailure"))
        spec["disk"]["smart_reason"] = pred.get("Reason")
    dr = _L(d.get("drive"))
    if dr and dr[0].get("Status"):
        spec["disk"] = spec.get("disk") or {}
        spec["disk"]["drive_status"] = dr[0]["Status"]
    for z in _L(d.get("thermal")):
        v = to_float(z.get("CurrentTemperature"))
        if v is not None and 0 < v / 10 - 273.15 < 125:
            spec["thermal_zone_c"] = round(v / 10 - 273.15, 1)
            spec["thermal_zone_src"] = "MSAcpi_ThermalZoneTemperature"
            break
    if "thermal_zone_c" not in spec:
        for z in _L(d.get("tz2")):
            v = to_float(z.get("Temperature"))          # whole Kelvin
            if v is not None and 0 < v - 273.15 < 125:
                spec["thermal_zone_c"] = round(v - 273.15, 1)
                spec["thermal_zone_src"] = "ThermalZoneInformation"
                break
    return spec


def collect_windows(notes: list) -> Tuple[Optional[dict], dict]:
    spec = base_specs()
    d = ps_json(PS_SCRIPT)
    if not d:
        notes.append("تعذّر تشغيل PowerShell/CIM: القراءة العميقة غير متاحة، اتعرض فقط اللي psutil قدر يقراه.")
    windows_spec_from_ps(d, spec)
    apply_nvidia(spec)
    dk = spec.get("disk") or {}
    sc = smartctl_best(dk.get("name") or "")
    if sc:
        merged = dict(dk)
        for k, v in sc.items():
            if v is not None and k != "name":
                merged[k] = v
        spec["disk"] = merged
        spec["smartctl"] = True
    if spec.get("disk_temp_c") and not (spec.get("disk") or {}).get("temp"):
        spec.setdefault("disk", {})["temp"] = spec["disk_temp_c"]
    # battery: powercfg report first (has history + usage), CIM counters as fallback
    bat = None
    tmp = os.path.join(tempfile.gettempdir(), f"llm-battery-{os.getpid()}.html")
    try:
        run(["powercfg", "/batteryreport", "/output", tmp], 60)
        if os.path.exists(tmp):
            with open(tmp, "rb") as fh:
                bat = parse_battery_report(decode(fh.read()))
            os.remove(tmp)
    except Exception:
        bat = None
    cim = d.get("bat") if isinstance(d.get("bat"), dict) else None
    if not (bat and bat.get("design") and bat.get("full")) and cim:
        dsg, fl_ = to_float(cim.get("design")), to_float(cim.get("full"))
        if dsg and fl_:
            bat = {"design": dsg, "full": fl_, "cycles": to_float(cim.get("cycles")) or None,
                   "history": [], "history_n": 0, "unit": "mWh", "source": "CIM"}
    elif bat and cim and not bat.get("cycles"):
        bat["cycles"] = to_float(cim.get("cycles")) or None
    if bat and bat.get("design") and bat.get("full"):
        bat.setdefault("source", "powercfg")
    else:
        bat = None
    if not is_admin():
        notes.append("السيرفر شغّال بدون صلاحيات Administrator: قراءات SMART وWear قد تكون غير متاحة. "
                     "شغّل start.bat ووافق على نافذة UAC.")
    return bat, spec


# ───────────────────────── Linux ─────────────────────────
def linux_batteries(root: str = "/") -> list:
    base = os.path.join(root, "sys/class/power_supply")
    out = []
    try:
        names = sorted(os.listdir(base))
    except Exception:
        return out
    for n in names:
        d = os.path.join(base, n)
        if read_file(os.path.join(d, "type")) != "Battery":
            continue
        if (read_file(os.path.join(d, "scope")) or "").lower() == "device":      # mouse / headset batteries
            continue
        ef, ed = to_float(read_file(os.path.join(d, "energy_full"))), to_float(read_file(os.path.join(d, "energy_full_design")))
        unit, design, full = "mWh", None, None
        if ef and ed:
            design, full = ed / 1000, ef / 1000                                   # uWh -> mWh
        else:
            cf, cd = to_float(read_file(os.path.join(d, "charge_full"))), to_float(read_file(os.path.join(d, "charge_full_design")))
            if cf and cd:
                v = to_float(read_file(os.path.join(d, "voltage_min_design"))) or to_float(read_file(os.path.join(d, "voltage_now")))
                if v:
                    design, full = cd * v / 1e9, cf * v / 1e9                     # uAh * uV -> mWh
                else:
                    design, full, unit = cd / 1000, cf / 1000, "mAh"
        if not (design and full):
            continue
        cyc = to_float(read_file(os.path.join(d, "cycle_count")))
        out.append({"design": round(design, 1), "full": round(full, 1), "cycles": cyc if cyc and cyc > 0 else None,
                    "unit": unit, "history": [], "history_n": 0, "source": "sysfs",
                    "chemistry": read_file(os.path.join(d, "technology")),
                    "maker": read_file(os.path.join(d, "manufacturer")),
                    "status": read_file(os.path.join(d, "status")),
                    "percent": to_float(read_file(os.path.join(d, "capacity")))})
    return out


def linux_dmi(root: str = "/") -> dict:
    g = lambda n: read_file(os.path.join(root, "sys/class/dmi/id", n))
    out = {}
    vendor, name, ver = g("sys_vendor"), g("product_name"), g("product_version")
    bad = {"", "none", "to be filled by o.e.m.", "default string", "system product name", "system version", "not applicable"}
    parts = []
    if vendor and vendor.lower() not in bad:
        parts.append(vendor)
    if ver and ver.lower() not in bad and (vendor or "").lower().startswith("lenovo"):
        parts.append(ver)
    elif name and name.lower() not in bad:
        parts.append(name)
    if parts:
        out["model"] = " ".join(parts)
    bd = g("bios_date")
    if bd:
        d = parse_report_date(bd)
        if d:
            out["bios_iso"] = d.isoformat()
    ct = to_float(g("chassis_type"))
    if ct is not None:
        out["is_portable"] = int(ct) in PORTABLE_CHASSIS
    raw = g("product_uuid") or read_file(os.path.join(root, "etc/machine-id"))
    if raw:
        out["device_raw_id"] = raw
    return out


def linux_cpu_name(root: str = "/") -> Optional[str]:
    txt = read_file(os.path.join(root, "proc/cpuinfo")) or ""
    for key in ("model name", "Model", "Hardware", "cpu model"):
        m = re.search(r"^" + key + r"\s*:\s*(.+)$", txt, re.M)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()
    out = run(["lscpu"], 10)
    m = re.search(r"^Model name:\s*(.+)$", out, re.M)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else None


def linux_gpus() -> list:
    out = run(["lspci", "-mm"], 10)
    names = []
    for line in out.splitlines():
        if re.search(r"VGA compatible|3D controller|Display controller", line):
            try:
                f = shlex.split(line)
            except ValueError:
                continue
            if len(f) >= 4:
                dev = re.sub(r"^.*\[(.+)\]$", r"\1", f[3])
                names.append(f"{re.sub(r'Corporation|Inc\.|\[|\]', '', f[2]).strip()} {dev}".strip())
    return names


def linux_sysdisk(root: str = "/") -> Optional[str]:
    """Block device name (e.g. nvme0n1, sda) that holds '/'."""
    src = run(["findmnt", "-no", "SOURCE", "/"], 5).strip()
    if src.startswith("/dev/"):
        pk = run(["lsblk", "-no", "PKNAME", src], 5).strip().splitlines()
        if pk and pk[0]:
            return pk[0].strip()
        return os.path.basename(src)
    try:
        for n in sorted(os.listdir(os.path.join(root, "sys/block"))):
            if not re.match(r"(loop|ram|zram|dm-|sr|fd)", n):
                return n
    except Exception:
        pass
    return None


def linux_disk(dev: Optional[str], root: str = "/") -> dict:
    if not dev:
        return {}
    b = os.path.join(root, "sys/block", dev)
    rot = read_file(os.path.join(b, "queue/rotational"))
    d = {"type": "nvme" if dev.startswith("nvme") else ("hdd" if rot == "1" else "ssd")}
    model = read_file(os.path.join(b, "device/model"))
    if model:
        d["name"] = model.strip()
    sz = to_float(read_file(os.path.join(b, "size")))
    if sz:
        d["size_gb"] = round(sz * 512 / 1e9)
    return d


def collect_linux(notes: list, root: str = "/") -> Tuple[Optional[dict], dict]:
    spec = base_specs()
    spec["cpu"] = linux_cpu_name(root) or spec.get("cpu")
    spec.update({k: v for k, v in linux_dmi(root).items()})
    try:
        osr = platform.freedesktop_os_release()
        spec["os"] = osr.get("PRETTY_NAME") or spec["os"]
    except Exception:
        pass
    gpus = linux_gpus()
    if gpus:
        spec["gpus"] = gpus
    apply_nvidia(spec)
    for vp in ("sys/class/drm/card0/device/mem_info_vram_total", "sys/class/drm/card1/device/mem_info_vram_total"):
        v = to_float(read_file(os.path.join(root, vp)))
        if v and v > 1e8:
            spec["vram_gb"] = max(spec.get("vram_gb") or 0, round(v / 2 ** 30, 1))
    dev = linux_sysdisk(root)
    disk = linux_disk(dev, root)
    sc = smartctl_best(disk.get("name") or "", device=f"/dev/{dev}" if dev else None)
    if sc:
        for k, v in sc.items():
            if v is not None and k != "name":
                disk[k] = v
        spec["smartctl"] = True
    elif disk:
        notes.append("لقراءة Wear وإجمالي الكتابة الحقيقيين للقرص على لينكس: ثبّت smartmontools" + ("" if is_admin() else " وشغّل بـ sudo") + ".")
    if spec.get("disk_temp_c") and not disk.get("temp"):
        disk["temp"] = spec["disk_temp_c"]
    if disk:
        spec["disk"] = disk
    bats = linux_batteries(root)
    bat = max(bats, key=lambda b: b["design"]) if bats else None
    return bat, spec


# ───────────────────────── macOS ─────────────────────────
def parse_ioreg_battery(xml: str) -> Optional[dict]:
    """`ioreg -r -n AppleSmartBattery -a` plist -> our battery dict."""
    if not xml.strip():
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
        full = mx if mx and mx > 100 else None          # Apple Silicon reports a percentage here
    if not (design and full):
        return None
    cyc = to_float(item.get("CycleCount"))
    t = to_float(item.get("Temperature"))
    return {"design": design, "full": full, "cycles": cyc if cyc and cyc > 0 else None, "unit": "mAh",
            "history": [], "history_n": 0, "source": "ioreg",
            "temp_c": round(t / 100, 1) if t and 500 < t < 9000 else None}


def collect_mac(notes: list) -> Tuple[Optional[dict], dict]:
    spec = base_specs()
    brand = run(["sysctl", "-n", "machdep.cpu.brand_string"], 5).strip()
    hw = {}
    try:
        js = json.loads(run(["system_profiler", "-json", "SPHardwareDataType", "SPDisplaysDataType"], 40) or "{}")
        hw = (js.get("SPHardwareDataType") or [{}])[0]
        gpus = [g.get("sppci_model") or g.get("_name") for g in js.get("SPDisplaysDataType", [])]
        spec["gpus"] = [g for g in gpus if g]
        for g in js.get("SPDisplaysDataType", []):
            m = re.search(r"(\d+)\s*(GB|MB)", str(g.get("spdisplays_vram") or g.get("spdisplays_vram_shared") or ""))
            if m:
                spec["vram_gb"] = max(spec.get("vram_gb") or 0, round(int(m.group(1)) / (1 if m.group(2) == "GB" else 1024), 1))
    except Exception:
        pass
    spec["cpu"] = brand or hw.get("chip_type") or hw.get("cpu_type") or spec.get("cpu")
    if hw.get("machine_name"):
        spec["model"] = f"Apple {hw['machine_name']} ({hw.get('machine_model', '')})".replace(" ()", "")
    spec["os"] = f"macOS {platform.mac_ver()[0]}"
    spec["device_raw_id"] = hw.get("platform_UUID")
    spec["is_portable"] = "book" in (hw.get("machine_name") or "").lower() if hw.get("machine_name") else None
    try:
        st = os.stat("/var/db/.AppleSetupDone")
        spec["os_install_iso"] = dt.date.fromtimestamp(getattr(st, "st_birthtime", st.st_ctime)).isoformat()
    except Exception:
        pass
    disk = {}
    try:
        info = plistlib.loads(run(["diskutil", "info", "-plist", "/"], 15).encode("utf-8"))
        disk["name"] = info.get("MediaName") or info.get("DeviceModel")
        disk["type"] = "nvme" if info.get("SolidState") and "PCI" in str(info.get("BusProtocol", "")) \
            else "ssd" if info.get("SolidState") else "hdd"
        smart = str(info.get("SMARTStatus") or "")
        if smart.lower().startswith("verified"):
            disk["smart_predict"] = False
        elif smart.lower().startswith("fail"):
            disk["smart_predict"] = True
        if info.get("TotalSize"):
            disk["size_gb"] = round(info["TotalSize"] / 1e9)
    except Exception:
        pass
    sc = smartctl_best(disk.get("name") or "")
    if sc:
        disk.update({k: v for k, v in sc.items() if v is not None and k != "name"})
        spec["smartctl"] = True
    if disk:
        spec["disk"] = disk
    bat = parse_ioreg_battery(run(["ioreg", "-r", "-n", "AppleSmartBattery", "-a"], 10))
    return bat, spec


def quick_device_id() -> Optional[str]:
    """Anonymous id of this machine without running a full scan (used by the history endpoints)."""
    raw = None
    if IS_LINUX:
        raw = linux_dmi().get("device_raw_id")
    elif IS_WIN:
        raw = (ps_json("[Console]::OutputEncoding=[Text.Encoding]::UTF8;@{uuid=(Get-CimInstance Win32_ComputerSystemProduct).UUID}|ConvertTo-Json -Compress", 30) or {}).get("uuid")
    elif IS_MAC:
        try:
            raw = json.loads(run(["system_profiler", "-json", "SPHardwareDataType"], 30))["SPHardwareDataType"][0].get("platform_UUID")
        except Exception:
            raw = None
    return hash_id(raw)


# ───────────────────────── orchestrator ─────────────────────────
def collect_all() -> Tuple[Optional[dict], dict, list]:
    """Read everything this machine can tell us. Returns (battery, spec, notes)."""
    t0, notes = time.time(), []
    if IS_WIN:
        bat, spec = collect_windows(notes)
        kind = "windows"
    elif IS_MAC:
        bat, spec = collect_mac(notes)
        kind = "macos"
    elif IS_LINUX:
        bat, spec = collect_linux(notes)
        kind = "linux"
    else:
        bat, spec, kind = None, base_specs(), platform.system().lower()
    if not spec.get("cpu"):
        pc = platform.processor()
        spec["cpu"] = pc if pc and not re.match(r"^(Intel64|AMD64|x86|i\d86)", pc) else None
    spec["os_kind"] = kind
    spec["is_admin"] = is_admin()
    spec["device_id"] = hash_id(spec.pop("device_raw_id", None))
    spec["scan_seconds"] = round(time.time() - t0, 1)
    if bat is None:
        if spec.get("is_portable") is False:
            notes.append("الجهاز ده مكتبي (Desktop): مفيش بطارية، فالتحليل بيعتمد على القرص والحرارة والأداء.")
        elif not spec.get("has_battery_hint"):
            notes.append("لم يتم العثور على بطارية يمكن قراءتها.")
    return bat, spec, notes
