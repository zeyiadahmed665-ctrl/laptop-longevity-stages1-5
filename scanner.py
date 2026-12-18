"""scanner.py - local security scanner.

Honest scope: this is a *heuristic* scanner plus a bridge to antivirus engines you already have
(Microsoft Defender, ClamAV, optional VirusTotal hash lookup). It finds disguised executables,
malicious-looking scripts, persistence (autoruns / tasks / cron / services), suspicious processes,
known-bad hashes, and disabled protection. It does NOT replace a real antivirus: "nothing found"
means "nothing suspicious that these checks can see".

Nothing is uploaded: files never leave the machine. Only SHA-256 hashes go to VirusTotal, and only if
VT_API_KEY is set. Nothing is deleted automatically; quarantine is a reversible move.
"""
import os
import re
import sys
import json
import math
import time
import shutil
import hashlib
import threading
import datetime as dt
import urllib.request
from typing import Optional

import collectors
from collectors import run, IS_WIN, IS_MAC, IS_LINUX, ps_json

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

EXEC_EXT = {".exe", ".dll", ".scr", ".com", ".pif", ".msi", ".sys", ".cpl", ".jar", ".apk", ".app", ".dmg", ".pkg"}
SCRIPT_EXT = {".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".hta", ".sh", ".py", ".pl",
              ".rb", ".lnk", ".reg", ".command", ".service", ".plist", ".desktop"}
DOC_EXT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".rtf", ".csv", ".jpg", ".jpeg", ".png",
           ".gif", ".bmp", ".mp3", ".mp4", ".avi", ".mkv", ".odt", ".html", ".htm"}
RISKY_DIR = re.compile(r"(?i)([\\/])(temp|tmp|downloads?|appdata|public|\$recycle\.bin|dev[\\/]shm|var[\\/]tmp|startup|programdata)([\\/]|$)")
DOUBLE_EXT = re.compile(r"(?i)\.(pdf|docx?|xlsx?|pptx?|txt|jpe?g|png|gif|mp3|mp4|zip|rar|rtf)\s*\.(exe|scr|bat|cmd|com|pif|vbs|js|jse|hta|lnk|ps1)$")
STRONG_DIR = re.compile(r"(?i)[\\/](temp|tmp|downloads?|public|\$recycle\.bin|dev[\\/]shm)[\\/]")
SKIP_DIRS = {"proc", "sys", "dev", "run", "snap", "winsxs", "servicing", "node_modules", ".git", "site-packages", "__pycache__"}
PROTECTED = re.compile(r"(?i)^(c:\\windows|/bin|/sbin|/usr|/lib|/lib64|/etc|/boot|/sys|/proc|/system|/library/system)([\\/]|$)")

# (regex, weight, short reason).  Weighted so that one weak hint alone never raises an alert.
RULES = [(re.compile(p, re.I | re.S), w, r) for p, w, r in [
    (r"powershell[^\n]{0,80}\s-(e|enc|encodedcommand)\s+[A-Za-z0-9+/=]{20,}", 5, "PowerShell بأمر مشفّر (Base64)"),
    (r"FromBase64String", 2, "فك تشفير Base64 داخل السكربت"),
    (r"\b(IEX|Invoke-Expression)\b", 2, "تنفيذ نص ديناميكي (IEX)"),
    (r"(DownloadString|DownloadFile|Invoke-WebRequest|Net\.WebClient|Start-BitsTransfer)", 2, "تحميل من الإنترنت داخل السكربت"),
    (r"-(w|windowstyle)\s+hidden", 2, "تشغيل نافذة مخفية"),
    (r"certutil[^\n]{0,40}-urlcache", 5, "تحميل ملف عبر certutil (أسلوب شائع للبرمجيات الخبيثة)"),
    (r"bitsadmin[^\n]{0,30}/transfer", 4, "تحميل عبر bitsadmin"),
    (r"mshta\s+(https?:|vbscript:|javascript:)", 5, "تشغيل كود من الإنترنت عبر mshta"),
    (r"regsvr32[^\n]{0,60}/i:https?://", 6, "تنفيذ كود بعيد عبر regsvr32 (Squiblydoo)"),
    (r"rundll32[^\n]{0,60}javascript:", 6, "تنفيذ جافاسكريبت عبر rundll32"),
    (r"eval\s*\(\s*(atob|unescape)|eval\(function\(p,a,c,k,e", 4, "كود جافاسكريبت مموّه (eval)"),
    (r"(\\x[0-9a-f]{2}){40,}", 3, "بيانات بصيغة hex طويلة (تمويه محتمل)"),
    (r"/dev/tcp/\d", 6, "Reverse shell عبر /dev/tcp"),
    (r"\bnc(at)?\b[^\n]{0,20}\s-e\s", 6, "Reverse shell عبر netcat"),
    (r"bash\s+-i\s+>&", 6, "Reverse shell عبر bash"),
    (r"(curl|wget)[^\n|]{0,120}\|\s*(ba)?sh", 4, "تحميل وتنفيذ مباشر (curl | sh)"),
    (r"base64\s+(-d|--decode)[^\n]{0,40}\|\s*(ba)?sh", 5, "فك تشفير وتنفيذ (base64 | sh)"),
    (r"stratum\+tcp://", 6, "اتصال بمجمّع تعدين عملات (Miner)"),
    (r"\b(xmrig|minerd|cpuminer)\b", 4, "اسم برنامج تعدين عملات"),
    (r"(your (files|documents) (have been|are) encrypted|decrypt your files)", 6, "نص يشبه رسالة فدية (Ransomware)"),
    (r"vssadmin[^\n]{0,20}delete\s+shadows", 7, "حذف النسخ الاحتياطية للظل (سلوك فدية)"),
    (r"(wevtutil\s+cl|Clear-EventLog)", 3, "مسح سجلات الأحداث"),
    (r"schtasks[^\n]{0,60}/create[^\n]{0,120}(AppData|Temp|powershell|mshta)", 4, "إنشاء مهمة مجدولة مشبوهة"),
    (r"reg\s+add[^\n]{0,80}\\Run\b", 3, "إضافة تشغيل تلقائي في الريجستري"),
    (r"Set-MpPreference[^\n]{0,60}-Disable(Realtime|Behavior)", 6, "تعطيل حماية Defender"),
    (r"Add-MpPreference[^\n]{0,40}-Exclusion", 5, "إضافة استثناء في Defender"),
    (r"mimikatz|sekurlsa::", 6, "أداة سرقة كلمات المرور (Mimikatz)"),
    (r"amsiInitFailed|AMSI[^\n]{0,30}bypass", 6, "تجاوز AMSI"),
]]
BIN_STRINGS = [(re.compile(p, re.I), w, r) for p, w, r in [
    (rb"stratum\+tcp://", 5, "عنوان مجمّع تعدين داخل الملف التنفيذي"),
    (rb"xmrig", 4, "اسم برنامج تعدين داخل الملف التنفيذي"),
    (rb"sekurlsa::logonpasswords|mimikatz", 6, "أثر أداة سرقة كلمات مرور"),
    (rb"your files (have been|are) encrypted", 6, "نص رسالة فدية داخل الملف"),
]]


# ───────────────────────── per-file analysis (pure, testable) ─────────────────────────
def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    n = len(data)
    return -sum((c / n) * math.log2(c / n) for c in counts if c)


def magic_kind(head: bytes) -> Optional[str]:
    if head[:2] == b"MZ" and len(head) >= 0x40:
        off = int.from_bytes(head[0x3C:0x40], "little")
        if 0 < off < len(head) - 4 and head[off:off + 4] == b"PE\0\0":
            return "pe"
        if off >= len(head):          # header larger than what we read: treat MZ + plausible offset as PE
            return "pe" if off < 4096 else None
    if head[:4] == b"\x7fELF":
        return "elf"
    if head[:4] in (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe"):
        return "macho"
    return None


def score_text(text: str):
    score, why = 0, []
    for rx, w, reason in RULES:
        if rx.search(text):
            score += w
            why.append(reason)
    return score, why


def load_known_bad(base_dir: str) -> dict:
    out = {}
    for fp in (os.path.join(base_dir, "data", "known_bad_hashes.txt"), os.path.join(collectors_data_dir(), "known_bad_hashes.txt")):
        try:
            with open(fp, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        parts = line.split(None, 1)
                        if re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
                            out[parts[0].lower()] = parts[1] if len(parts) > 1 else "known-bad"
        except OSError:
            pass
    return out


def collectors_data_dir() -> str:
    import history
    return history.data_dir()


def sha256_file(path: str, limit: int = 200 * 2 ** 20) -> Optional[str]:
    try:
        if os.path.getsize(path) > limit:
            return None
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def analyze_file(path: str, known_bad: dict, st=None) -> Optional[dict]:
    """Return a finding dict (without severity yet) or None. Cheap checks first."""
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    risky = bool(RISKY_DIR.search(path))
    is_exec_ext, is_script, is_doc = ext in EXEC_EXT, ext in SCRIPT_EXT, ext in DOC_EXT
    score, why = 0, []
    if "\u202e" in name:
        score += 9
        why.append("الاسم فيه حرف عكس الاتجاه (RTL override) لإخفاء الامتداد الحقيقي")
    if DOUBLE_EXT.search(name):
        score += 8
        why.append("امتداد مزدوج: الملف يبدو مستندًا لكنه قابل للتشغيل")
    if not (is_exec_ext or is_script or is_doc or risky or score):
        return None
    try:
        st = st or os.stat(path)
        if st.st_size == 0:
            return None
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return None
    kind = magic_kind(head)
    executable = kind is not None or is_exec_ext
    if kind and is_doc:
        score += 8
        why.append(f"الملف بامتداد {ext} لكن محتواه برنامج تنفيذي ({kind.upper()}): ملف متنكّر")
    if executable and risky:
        score += 1
        why.append("ملف تنفيذي في مجلد مؤقت/تحميلات")
    if kind == "elf" and name.startswith(".") and re.search(r"(?i)[\\/](tmp|dev[\\/]shm|var[\\/]tmp)[\\/]", path):
        score += 4
        why.append("ملف تنفيذي مخفي في مجلد مؤقت")
    if IS_WIN and executable and getattr(st, "st_file_attributes", 0) & 2:
        score += 3
        why.append("ملف تنفيذي بخاصية Hidden")
    if kind and st.st_size < 20 * 2 ** 20:
        try:
            with open(path, "rb") as f:
                blob = f.read(3 * 2 ** 20)
        except OSError:
            blob = head
        if entropy(blob[:524288]) >= 7.3 and (risky or score):
            score += 2
            why.append("إنتروبي عالية: ملف مضغوط/مشفّر (Packed)")
        extra = 0
        for rx, w, reason in BIN_STRINGS:
            if rx.search(blob):
                extra += w
                why.append(reason)
        score += min(extra, 8)
    elif (is_script or (risky and not executable and not is_doc)) and st.st_size <= 1_000_000:
        try:
            with open(path, "r", errors="ignore") as f:
                text = f.read(1_000_000)
            s, w = score_text(text)
            score += min(s, 14)
            why += w
        except OSError:
            pass
    sha = None
    if executable or is_script or score >= 3:
        sha = sha256_file(path)
        if sha and sha in known_bad:
            score += 100
            why.insert(0, f"البصمة (SHA-256) مطابقة لبرمجية معروفة: {known_bad[sha]}")
    if score < 3:
        return None
    return {"path": path, "name": name, "score": score, "reasons": why, "sha256": sha, "size": st.st_size,
            "category": "file", "modified": dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")}


def severity(score: int) -> str:
    return "high" if score >= 8 else "medium" if score >= 4 else "low"


# ───────────────────────── system-level checks ─────────────────────────
PS_SEC = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='SilentlyContinue'; $o=@{};
$o.mp=Get-MpComputerStatus | Select-Object AntivirusEnabled,RealTimeProtectionEnabled,AntivirusSignatureLastUpdated,AMServiceEnabled,BehaviorMonitorEnabled;
$o.pref=Get-MpPreference | Select-Object ExclusionPath,ExclusionProcess,ExclusionExtension;
$o.threats=@(Get-MpThreatDetection | Select-Object -First 50 ThreatID,@{n='Res';e={$_.Resources -join ';'}},@{n='When';e={[string]$_.InitialDetectionTime}});
$o.names=@(Get-MpThreat | Select-Object ThreatID,ThreatName,SeverityID,IsActive);
$o.fw=@(Get-NetFirewallProfile | Select-Object Name,Enabled);
$o.run=@(foreach($k in 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run','HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce','HKLM:\Software\Microsoft\Windows\CurrentVersion\Run','HKLM:\Software\Microsoft\Windows\CurrentVersion\RunOnce','HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run'){$p=Get-ItemProperty $k; if($p){$p.PSObject.Properties | Where-Object { $_.Name -notmatch '^PS' } | ForEach-Object {[pscustomobject]@{Key=$k;Name=$_.Name;Value=[string]$_.Value}}}});
$o.tasks=@(Get-ScheduledTask | Where-Object { $_.TaskPath -notlike '\Microsoft\*' } | ForEach-Object {[pscustomobject]@{Name=$_.TaskName;Path=$_.TaskPath;Act=(($_.Actions | ForEach-Object { $_.Execute + ' ' + $_.Arguments }) -join ' | ')}});
$o.svc=@(Get-CimInstance Win32_Service | Where-Object { $_.PathName -match 'AppData|\\Temp\\|\\Users\\|ProgramData' } | Select-Object Name,PathName,StartMode,State);
$o.wmi=@(Get-CimInstance -Namespace root/subscription -ClassName CommandLineEventConsumer | Select-Object Name,CommandLineTemplate);
$o.hosts=@(Get-Content "$env:SystemRoot\System32\drivers\etc\hosts" | Where-Object { $_ -notmatch '^\s*#' -and $_.Trim() });
$o|ConvertTo-Json -Depth 4 -Compress
"""
KNOWN_SITES = re.compile(r"(?i)(google|microsoft|windowsupdate|kaspersky|avast|eset|symantec|norton|mcafee|bitdefender|malwarebytes|paypal|facebook|bank)")
SYSTEM_PROC = {"svchost.exe", "lsass.exe", "csrss.exe", "winlogon.exe", "services.exe", "smss.exe", "wininit.exe", "explorer.exe"}


def F(sev, title, reasons, category, path=None, score=None):
    return {"severity": sev, "title": title, "reasons": reasons if isinstance(reasons, list) else [reasons],
            "category": category, "path": path, "score": score if score is not None else {"high": 9, "medium": 5, "low": 2, "info": 0}[sev]}


def _cmd_finding(kind: str, name: str, cmd: str, out: list):
    s, why = score_text(cmd or "")
    if STRONG_DIR.search(cmd or "") and re.search(r"(?i)\.(exe|bat|cmd|ps1|vbs|js|scr)", cmd or ""):
        s += 4
        why.append("يشغّل ملفًا من مجلد مؤقت/تحميلات (غير معتاد للبرامج المثبّتة)")
    if s >= 4:
        out.append(F(severity(s), f"{kind} مشبوه: {name}", why + [f"الأمر: {(cmd or '')[:200]}"], "persistence", None, s))


def analyze_windows_system(d: dict) -> list:
    out = []
    mp = d.get("mp") or {}
    if mp:
        if mp.get("AntivirusEnabled") is False or mp.get("AMServiceEnabled") is False:
            out.append(F("high", "مضاد الفيروسات (Defender) متوقف", "لو مفيش مضاد بديل منصّب فجهازك بدون حماية.", "protection"))
        elif mp.get("RealTimeProtectionEnabled") is False:
            out.append(F("high", "الحماية اللحظية (Real-time) مقفولة", "فعّلها من Windows Security > Virus & threat protection.", "protection"))
        upd = str(mp.get("AntivirusSignatureLastUpdated") or "")
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", upd) or re.search(r"/Date\((\d+)\)/", upd)
        try:
            if m and len(m.groups()) == 3:
                age = (dt.date.today() - dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))).days
            elif m:
                age = (dt.datetime.now() - dt.datetime.fromtimestamp(int(m.group(1)) / 1000)).days
            else:
                age = None
            if age is not None and age > 7:
                out.append(F("medium", f"تعريفات الفيروسات قديمة ({age} يوم)", "حدّث التعريفات من Windows Update.", "protection"))
        except (ValueError, OverflowError):
            pass
    names = {str(n.get("ThreatID")): n for n in (d.get("names") or []) if isinstance(n, dict)}
    for t in (d.get("threats") or []):
        if not isinstance(t, dict):
            continue
        n = names.get(str(t.get("ThreatID")), {})
        out.append(F("high", f"Defender رصد تهديدًا: {n.get('ThreatName') or t.get('ThreatID')}",
                     [f"المورد: {str(t.get('Res'))[:200]}", f"وقت الرصد: {t.get('When')}"] +
                     (["التهديد لسه نشط"] if n.get("IsActive") else []), "defender", None, 12))
    for p in (d.get("fw") or []):
        if isinstance(p, dict) and p.get("Enabled") in (False, 0):
            out.append(F("medium", f"جدار الحماية مقفول على بروفايل {p.get('Name')}", "فعّل Windows Firewall.", "protection"))
    pref = d.get("pref") or {}
    ex = [x for k in ("ExclusionPath", "ExclusionProcess", "ExclusionExtension") for x in (pref.get(k) or []) if x and "N/A" not in str(x)]
    if ex:
        risky = [x for x in ex if RISKY_DIR.search(str(x))]
        out.append(F("high" if risky else "low", f"في {len(ex)} استثناء في Defender", ["البرمجيات الخبيثة غالبًا بتضيف استثناءات لنفسها. راجعها لو مش إنت اللي ضفتها."] + [str(x) for x in ex[:6]], "protection", None, 9 if risky else 2))
    for r in (d.get("run") or []):
        _cmd_finding("برنامج تشغيل تلقائي (Registry Run)", r.get("Name"), r.get("Value"), out)
    for t in (d.get("tasks") or []):
        _cmd_finding("مهمة مجدولة", t.get("Name"), t.get("Act"), out)
    for s in (d.get("svc") or []):
        _cmd_finding("خدمة", s.get("Name"), s.get("PathName"), out)
        if RISKY_DIR.search(s.get("PathName") or "") and not any(f["title"].endswith(str(s.get("Name"))) for f in out):
            out.append(F("low", f"خدمة بتشتغل من مجلد مستخدم: {s.get('Name')}", [str(s.get("PathName"))[:200]], "persistence"))
    for w in (d.get("wmi") or []):
        out.append(F("high", f"WMI event consumer: {w.get('Name')}", ["أسلوب persistence نادر الاستخدام في البرامج العادية.", str(w.get("CommandLineTemplate"))[:200]], "persistence", None, 9))
    for line in (d.get("hosts") or []):
        parts = str(line).split()
        if len(parts) >= 2 and parts[0] not in ("127.0.0.1", "0.0.0.0", "::1") and KNOWN_SITES.search(parts[1]):
            out.append(F("medium", f"ملف hosts بيحوّل موقع مهم: {parts[1]}", [f"{parts[0]} {parts[1]}", "ممكن يكون إعادة توجيه خبيثة."], "network", None, 5))
    return out


def check_processes() -> list:
    out = []
    if not psutil:
        return out
    for p in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            exe = p.info.get("exe") or ""
            name = (p.info.get("name") or "").lower()
            cmd = " ".join(p.info.get("cmdline") or [])[:300]
            s, why = 0, []
            if "(deleted)" in exe:
                s += 4
                why.append("الملف التنفيذي اتحذف من القرص والعملية لسه شغّالة")
            if exe and STRONG_DIR.search(exe):
                s += 4
                why.append("شغّالة من مجلد مؤقت/تحميلات")
            if IS_WIN and name in SYSTEM_PROC and exe and not exe.lower().startswith((os.environ.get("SystemRoot", r"C:\Windows").lower())):
                s += 8
                why.append("اسمها اسم عملية نظام لكن مسارها مش مسار ويندوز (انتحال)")
            cs, cw = score_text(cmd)
            if cs >= 4:
                s += cs
                why += cw
            if s >= 4:
                out.append(F(severity(s), f"عملية مشبوهة: {p.info.get('name')} (PID {p.pid})", why + [exe or cmd], "process", exe or None, s))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return out


def check_unix_persistence() -> list:
    out = []
    home = os.path.expanduser("~")
    files = ["/etc/crontab", "/etc/rc.local", os.path.join(home, ".bashrc"), os.path.join(home, ".profile"), os.path.join(home, ".zshrc"),
             os.path.join(home, ".bash_profile")]
    for d in ("/etc/cron.d", "/var/spool/cron", "/var/spool/cron/crontabs", "/etc/profile.d", os.path.join(home, ".config/systemd/user"),
              os.path.join(home, ".config/autostart"), os.path.join(home, "Library/LaunchAgents"), "/Library/LaunchAgents", "/Library/LaunchDaemons"):
        try:
            files += [os.path.join(d, n) for n in os.listdir(d)]
        except OSError:
            pass
    for fp in files:
        try:
            if os.path.isfile(fp) and os.path.getsize(fp) < 500_000:
                s, why = score_text(open(fp, errors="ignore").read())
                if RISKY_DIR.search(open(fp, errors="ignore").read()) and fp.endswith((".plist", ".service", ".desktop", "crontab")):
                    s += 2
                if s >= 4:
                    out.append(F(severity(s), f"ملف تشغيل تلقائي مشبوه: {os.path.basename(fp)}", why, "persistence", fp, s))
        except OSError:
            continue
    pre = "/etc/ld.so.preload"
    try:
        if os.path.isfile(pre) and open(pre).read().strip():
            out.append(F("high", "ملف /etc/ld.so.preload غير فارغ", ["أسلوب شائع لإخفاء البرمجيات الخبيثة (rootkit). راجع محتواه."], "persistence", pre, 9))
    except OSError:
        pass
    return out


def system_checks() -> tuple:
    """Returns (findings, engines_notes)."""
    findings, notes = [], []
    if IS_WIN:
        d = ps_json(PS_SEC, 120)
        if d:
            findings += analyze_windows_system(d)
            notes.append("Microsoft Defender + Autoruns + Scheduled Tasks")
        else:
            notes.append("تعذّر تشغيل PowerShell: فحص النظام محدود.")
    else:
        findings += check_unix_persistence()
        notes.append("Persistence (cron/systemd/launchd/profile)")
    findings += check_processes()
    return findings, notes


# ───────────────────────── external engines ─────────────────────────
def run_clamav(paths: list, timeout: int = 900) -> list:
    exe = shutil.which("clamscan")
    if not exe:
        return []
    out = run([exe, "-r", "-i", "--no-summary", "--max-filesize=100M"] + paths, timeout)
    found = []
    for line in out.splitlines():
        m = re.match(r"^(.*): (.+) FOUND$", line)
        if m:
            found.append(F("high", f"ClamAV: {m.group(2)}", [f"الملف: {m.group(1)}"], "clamav", m.group(1), 12))
    return found


def run_defender_scan(path: Optional[str], timeout: int = 1200) -> bool:
    if not IS_WIN:
        return False
    cmd = f"Start-MpScan -ScanType CustomScan -ScanPath '{path}'" if path else "Start-MpScan -ScanType QuickScan"
    run(["powershell", "-NoProfile", "-Command", cmd], timeout)
    return True


def vt_lookup(sha: str) -> Optional[dict]:
    key = os.environ.get("VT_API_KEY")
    if not key:
        return None
    try:
        req = urllib.request.Request(f"https://www.virustotal.com/api/v3/files/{sha}", headers={"x-apikey": key})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())["data"]["attributes"]["last_analysis_stats"]
    except Exception:
        return None


# ───────────────────────── job runner ─────────────────────────
def scan_roots(mode: str, custom: Optional[str] = None) -> list:
    home = os.path.expanduser("~")
    if mode == "custom" and custom:
        return [custom]
    if IS_WIN:
        env = os.environ
        quick = [os.path.join(home, x) for x in ("Downloads", "Desktop", "Documents")] + \
                [env.get("TEMP", ""), env.get("APPDATA", ""), env.get("PUBLIC", ""),
                 os.path.join(env.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup"),
                 os.path.join(env.get("ProgramData", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")]
        if mode == "full":
            drives = [p.mountpoint for p in psutil.disk_partitions(all=False) if "cdrom" not in p.opts] if psutil else ["C:\\"]
            return drives
    elif IS_MAC:
        quick = [os.path.join(home, x) for x in ("Downloads", "Desktop", "Documents", "Library/LaunchAgents")] + ["/tmp", "/Library/LaunchAgents", "/Library/LaunchDaemons"]
        if mode == "full":
            return [home, "/Applications", "/tmp", "/Library", "/usr/local"]
    else:
        quick = [os.path.join(home, x) for x in ("Downloads", "Desktop", "Documents", ".config/autostart", ".local/share")] + ["/tmp", "/var/tmp", "/dev/shm"]
        if mode == "full":
            return [home, "/tmp", "/var", "/opt", "/usr/local", "/etc", "/srv"]
    return [q for q in quick if q and os.path.exists(q)]


_LOCK = threading.Lock()
JOB: dict = {"state": "idle"}


def new_job(mode: str, path: Optional[str]) -> dict:
    return {"id": hashlib.md5(f"{time.time()}".encode()).hexdigest()[:8], "state": "running", "mode": mode, "path": path,
            "started": time.time(), "finished": None, "cancel": False,
            "progress": {"files": 0, "inspected": 0, "dirs": 0, "current": ""}, "findings": [], "engines": [], "summary": None, "notes": []}


def walk(root: str, job: dict, known_bad: dict, skip_prefixes: list, max_files: int, deadline: float, max_depth: int):
    stack = [(root, 0)]
    prog = job["progress"]
    while stack:
        if job["cancel"] or time.time() > deadline or prog["files"] >= max_files:
            return
        cur, depth = stack.pop()
        if any(os.path.abspath(cur).startswith(sp) for sp in skip_prefixes):
            continue
        prog["dirs"] += 1
        prog["current"] = cur[-90:]
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if e.name.lower() not in SKIP_DIRS and depth < max_depth:
                                stack.append((e.path, depth + 1))
                        elif e.is_file(follow_symlinks=False):
                            prog["files"] += 1
                            f = analyze_file(e.path, known_bad, e.stat(follow_symlinks=False))
                            if f:
                                prog["inspected"] += 1
                                f["severity"] = severity(f["score"])
                                job["findings"].append(f)
                    except OSError:
                        continue
        except (PermissionError, OSError):
            continue


def run_job(job: dict, base_dir: str, opts: dict):
    try:
        known = load_known_bad(base_dir)
        mode, custom = job["mode"], job["path"]
        skip = [os.path.abspath(base_dir), os.path.join(collectors_data_dir())]
        skip = [os.path.abspath(s) for s in skip]
        job["engines"].append("فحص ذكي (Heuristics) للملفات + Hash معروف")
        sysf, notes = system_checks() if mode != "custom" else ([], [])
        job["engines"] += notes
        job["findings"] += [dict(f, sha256=None) for f in sysf]
        roots = scan_roots(mode, custom)
        quick = mode != "full"
        max_files, deadline = (400_000 if quick else 4_000_000), time.time() + (600 if quick else 5400)
        for r in roots:
            if os.path.isfile(r):
                f = analyze_file(r, known)
                job["progress"]["files"] += 1
                if f:
                    f["severity"] = severity(f["score"]); job["findings"].append(f)
            else:
                walk(r, job, known, skip, max_files, deadline, 7 if quick else 30)
            if job["cancel"]:
                break
        if not job["cancel"]:
            if shutil.which("clamscan") and opts.get("clamav", True):
                job["engines"].append("ClamAV")
                job["progress"]["current"] = "ClamAV يفحص..."
                job["findings"] += run_clamav(roots if quick else roots[:3], 900)
            if opts.get("defender_scan") and IS_WIN:
                job["engines"].append("Microsoft Defender (Start-MpScan)")
                job["progress"]["current"] = "Defender يفحص..."
                run_defender_scan(custom if mode == "custom" else None)
                d = ps_json(PS_SEC, 120)
                job["findings"] += [f for f in analyze_windows_system(d) if f["category"] == "defender"]
            if os.environ.get("VT_API_KEY"):
                job["engines"].append("VirusTotal (بصمات فقط)")
                cands = sorted([f for f in job["findings"] if f.get("sha256")], key=lambda x: -x["score"])[:int(os.environ.get("VT_MAX", "8"))]
                for f in cands:
                    st = vt_lookup(f["sha256"])
                    if st:
                        mal = st.get("malicious", 0) + st.get("suspicious", 0)
                        f["vt"] = st
                        if mal >= 5:
                            f["score"] += 100; f["reasons"].insert(0, f"VirusTotal: {mal} محرك بيصنّفه خبيث"); f["severity"] = "high"
                        elif mal >= 1:
                            f["score"] += 4; f["reasons"].append(f"VirusTotal: {mal} محرك بيصنّفه مشبوه"); f["severity"] = severity(f["score"])
                    time.sleep(float(os.environ.get("VT_DELAY", "15.5")))
        job["findings"].sort(key=lambda f: (-{"high": 3, "medium": 2, "low": 1, "info": 0}[f["severity"]], -f["score"]))
        counts = {s: sum(1 for f in job["findings"] if f["severity"] == s) for s in ("high", "medium", "low")}
        verdict = "infected" if counts["high"] else "review" if counts["medium"] else "clean"
        job["summary"] = {"verdict": verdict, "counts": counts, "files": job["progress"]["files"], "dirs": job["progress"]["dirs"],
                          "seconds": round(time.time() - job["started"], 1), "cancelled": job["cancel"], "roots": roots}
        job["notes"].append("ده فحص ذكي بالـ Heuristics مش بديل لمضاد فيروسات كامل: «مفيش نتائج» معناها «مفيش مشبوه نقدر نكتشفه». "
                            "لو في نتائج عالية الخطورة، شغّل فحص كامل بـ Defender/Malwarebytes وافصل النت لحد ما تتأكد.")
        job["state"] = "cancelled" if job["cancel"] else "done"
    except Exception as e:  # pragma: no cover
        job["state"], job["error"] = "error", str(e)
    finally:
        job["finished"] = time.time()
        job["progress"]["current"] = ""


def start(mode: str, path: Optional[str], base_dir: str, opts: Optional[dict] = None) -> Optional[dict]:
    global JOB
    with _LOCK:
        if JOB.get("state") == "running":
            return None
        JOB = new_job(mode, path)
        threading.Thread(target=run_job, args=(JOB, base_dir, opts or {}), daemon=True).start()
        return JOB


def public(job: dict, with_findings: bool = True) -> dict:
    if job.get("state") == "idle":
        return {"state": "idle"}
    d = {k: job.get(k) for k in ("id", "state", "mode", "progress", "engines", "summary", "notes", "error")}
    d["elapsed"] = round((job.get("finished") or time.time()) - job["started"], 1)
    d["found"] = len(job["findings"])
    if with_findings:
        d["findings"] = job["findings"][:400]
    return d


# ───────────────────────── quarantine (reversible) ─────────────────────────
def qdir() -> str:
    d = os.path.join(collectors_data_dir(), "quarantine")
    os.makedirs(d, exist_ok=True)
    return d


def _qmeta():
    fp = os.path.join(qdir(), "index.json")
    try:
        return json.load(open(fp, encoding="utf-8")), fp
    except (OSError, ValueError):
        return {}, fp


def quarantine(path: str, allowed: set) -> dict:
    path = os.path.abspath(path)
    if path not in allowed:
        raise ValueError("الملف مش من نتائج آخر فحص.")
    if PROTECTED.match(path):
        raise ValueError("ملفات النظام محمية ومينفعش تتحرك من هنا.")
    if not os.path.isfile(path):
        raise ValueError("الملف مش موجود.")
    sha = sha256_file(path) or "nohash"
    meta, fp = _qmeta()
    qid = f"{sha[:10]}-{int(time.time())}"
    dest = os.path.join(qdir(), f"{qid}.quar")
    shutil.move(path, dest)
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    meta[qid] = {"orig": path, "sha256": sha, "name": os.path.basename(path), "when": dt.datetime.now().isoformat(timespec="seconds")}
    json.dump(meta, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return {"id": qid, **meta[qid]}


def restore(qid: str) -> dict:
    meta, fp = _qmeta()
    if qid not in meta:
        raise ValueError("مش موجود في الحجر.")
    m = meta[qid]
    if os.path.exists(m["orig"]):
        raise ValueError("في ملف تاني بنفس المسار الأصلي.")
    os.makedirs(os.path.dirname(m["orig"]), exist_ok=True)
    shutil.move(os.path.join(qdir(), f"{qid}.quar"), m["orig"])
    del meta[qid]
    json.dump(meta, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return m


def quarantine_list() -> list:
    meta, _ = _qmeta()
    return [{"id": k, **v} for k, v in sorted(meta.items(), key=lambda kv: kv[1]["when"], reverse=True)]
