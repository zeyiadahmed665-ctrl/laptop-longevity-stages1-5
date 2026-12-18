"""parsers.py - readers for Windows report files (battery-report.html, dxdiag.txt).

Pure functions, no hardware access. Used by the uploaded-files flow AND by the
Windows local scan (which generates the same report itself).
"""
import re
import datetime as dt
from typing import Optional

# Arabic-Indic / Persian digits and separators -> ASCII (reports on Arabic Windows)
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٬٫", "01234567890123456789,.")


def norm_digits(s: str) -> str:
    return (s or "").translate(_DIGITS)


def decode(b: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16"):
        try:
            t = b.decode(enc)
            if "\x00" not in t:
                return t
        except UnicodeError:
            pass
    return b.decode("latin-1", "ignore")


def fl(s) -> Optional[float]:
    try:
        return float(str(s).strip().replace(",", "."))
    except (ValueError, TypeError):
        return None


def parse_report_date(s: str):
    """Parse a date cell from a powercfg report (ISO, US, or 'Jan 5, 2024')."""
    s = norm_digits(s or "").strip()
    first = re.split(r"\s+", s)[0] if s else ""
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(first, fmt).date()
        except ValueError:
            pass
    try:
        return dt.datetime.strptime(s, "%b %d, %Y").date()
    except ValueError:
        return None


_DATE = r"\d{4}-\d{2}-\d{2}"
_DUR = r"(?:\d+:\d{2}:\d{2}|-)"


def _cells(row_html: str):
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, re.S | re.I)]


def _hms(s: str) -> float:
    if s.strip() in ("-", ""):
        return 0.0
    h, m, sec = (int(x) for x in s.split(":"))
    return h + m / 60 + sec / 3600


def parse_battery_report(html: str) -> dict:
    """Parses `powercfg /batteryreport` (English OR localized layout).

    Returns design/full capacity (mWh), cycle count, the capacity-history
    table (real decay curve) and the usage-history table, from which the
    REAL average daily on-time (hours/day) is computed.
    """
    html = norm_digits(html)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))

    def cap(label):
        m = re.search(label + r"\s*([\d,\.]+)\s*mWh", text, re.I)
        return float(m.group(1).replace(",", "")) if m else None

    m = re.search(r"CYCLE COUNT\s*([\d,]+)", text, re.I)
    cycles = float(m.group(1).replace(",", "")) if m else None
    design = cap("DESIGN CAPACITY")
    full = cap("FULL CHARGE CAPACITY")
    localized = False

    # Localized report (Arabic, French, ...): labels differ but the order does not:
    # DESIGN CAPACITY, FULL CHARGE CAPACITY, CYCLE COUNT in the first battery table.
    if design is None or full is None:
        hits = list(re.finditer(r"([\d,\.]+)\s*mWh", text))
        if len(hits) >= 2:
            design = float(hits[0].group(1).replace(",", ""))
            full = float(hits[1].group(1).replace(",", ""))
            localized = True
            if cycles is None:
                tail = text[hits[1].end():hits[1].end() + 90]
                mc = re.match(r"\D{0,70}?(\d{1,5})(?![\d\-:/.,])", tail)
                cycles = float(mc.group(1)) if mc else None
    if design and full and full > design * 1.5:   # sanity: a value from another table
        full = None

    # --- capacity history (date + full-charge capacity over time) ---
    history, seen = [], set()
    # --- usage history (battery + AC on-time per period) ---
    usage_rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = _cells(row)
        if len(cells) < 2:
            continue
        mwh = re.search(r"([\d,\.]+)\s*mWh", cells[1], re.I)
        d = parse_report_date(cells[0])
        if d is not None and mwh:
            val = float(mwh.group(1).replace(",", ""))
            if val > 0 and d not in seen:
                seen.add(d)
                history.append({"date": d.isoformat(), "full": val, "design": design})
            continue
        if len(cells) >= 3 and re.fullmatch(_DATE + r"(?:\s*-\s*" + _DATE + r")?", cells[0]) \
                and re.fullmatch(_DUR, cells[1]) and re.fullmatch(_DUR, cells[2]):
            parts = re.findall(_DATE, cells[0])
            try:
                a = dt.date.fromisoformat(parts[0])
                b = dt.date.fromisoformat(parts[-1])
            except ValueError:
                continue
            usage_rows.append((a, b, _hms(cells[1]) + _hms(cells[2])))
    history.sort(key=lambda r: r["date"])

    usage_days = usage_hours = span_days = None
    if usage_rows:
        d0 = min(r[0] for r in usage_rows)
        d1 = max(max(r[1], r[0] + dt.timedelta(days=1)) for r in usage_rows)
        span_days = max(1, (d1 - d0).days)
        total = sum(r[2] for r in usage_rows)
        usage_days = span_days
        if span_days >= 7 and total > 0:
            avg = total / span_days
            if 0.2 <= avg <= 24:
                usage_hours = round(avg, 2)

    return {"design": design, "full": full, "cycles": cycles if cycles else None,
            "history": history, "history_n": len(history),
            "usage_days": usage_days, "usage_hours_per_day": usage_hours,
            "localized": localized, "unit": "mWh"}


def parse_dxdiag(t: str) -> dict:
    def f(k):
        m = re.search(r"^\s*" + k + r":\s*(.+)$", t, re.M | re.I)
        return m.group(1).strip() if m else None

    s = {}
    cpu = f("Processor")
    if cpu:
        s["cpu"] = re.split(r"\s*\(\d+\s*CPUs?\)", cpu)[0].strip()
        m = re.search(r"\((\d+)\s*CPUs?\)", cpu)
        s["cores"] = int(m.group(1)) if m else None
        m = re.search(r"~\s*([\d.]+)\s*GHz", cpu)
        s["ghz"] = float(m.group(1)) if m else None
    m = re.search(r"^\s*Memory:\s*([\d,]+)\s*MB", t, re.M | re.I)
    if m:
        s["ram_gb"] = round(float(m.group(1).replace(",", "")) / 1024, 1)
    m = re.search(r"Available OS Memory:\s*([\d,]+)\s*MB", t, re.I)
    if m:
        s["ram_avail_gb"] = round(float(m.group(1).replace(",", "")) / 1024, 1)
    s["gpus"] = [g.strip() for g in re.findall(r"Card name:\s*(.+)", t)]
    vr = [float(v.replace(",", "")) for v in re.findall(r"Dedicated Memory:\s*([\d,]+)\s*MB", t)]
    s["vram_gb"] = round(max(vr) / 1024, 1) if vr else 0
    s["os"] = f("Operating System")
    s["model"] = " ".join(x for x in (f("System Manufacturer"), f("System Model")) if x)
    m = re.search(r"BIOS:.*?(\d{1,2})/(\d{1,2})/(\d{4})", t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            s["bios_iso"] = dt.date(y, a if a <= 12 else b, b if a <= 12 else a).isoformat()
        except ValueError:
            pass
    return s
