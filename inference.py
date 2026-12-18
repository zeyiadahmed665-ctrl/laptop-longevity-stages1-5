"""inference.py - logical estimates derived from REAL readings.

* cpu_launch_year : CPU model name -> launch year (upper bound on device age)
* estimate_age    : BIOS / OS-install dates + CPU generation -> age window
* estimate_hours  : user value > battery-report usage > SMART power-on hours > assumption
"""
import re
import datetime as dt
from typing import Optional, Tuple

_INTEL_GEN_YEAR = {2: 2011, 3: 2012, 4: 2013, 5: 2015, 6: 2015, 7: 2016, 8: 2017, 9: 2018,
                   10: 2019, 11: 2020, 12: 2022, 13: 2023, 14: 2024}
_RYZEN_YEAR = {1: 2017, 2: 2018, 3: 2019, 4: 2020, 5: 2021, 6: 2022, 7: 2023, 8: 2024, 9: 2025}
_APPLE_YEAR = {1: 2020, 2: 2022, 3: 2023, 4: 2024, 5: 2025}


def cpu_launch_year(name: Optional[str]) -> Optional[int]:
    """Launch year of a CPU from its marketing name; None when it cannot be told."""
    n = (name or "").upper()
    if not n:
        return None
    m = re.search(r"APPLE\s+M(\d)", n)
    if m:
        return _APPLE_YEAR.get(int(m.group(1)))
    m = re.search(r"CORE\(?T?M?\)?\s*ULTRA\s*[3579]\s*(\d)\d{2}", n)
    if m:
        return 2024 if m.group(1) in "12" else None
    if re.search(r"RYZEN\s*AI", n):
        return 2024
    m = re.search(r"RYZEN\s*[3579]\s*(?:PRO\s*)?(\d)\d{3}", n)
    if m:
        return _RYZEN_YEAR.get(int(m.group(1)))
    m = re.search(r"I[3579]-(\d{4,5})", n)
    if m:
        digits = m.group(1)
        if len(digits) == 5:
            gen = int(digits[:2])
        elif digits[0] == "1":          # 10xx..14xx: 10th gen and newer (4 digits)
            gen = int(digits[:2])
        else:
            gen = int(digits[0])
        return _INTEL_GEN_YEAR.get(gen)
    return None


def _iso(s):
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def estimate_age(spec: dict, user_age: Optional[float], today: Optional[dt.date] = None) -> Tuple[float, str, list]:
    """Return (age_years, source, notes). source in user|bios|os|cpu|assumed.

    Logic: BIOS date is the best direct reading, but a BIOS update makes it too
    recent. The CPU generation gives a window: a laptop is never older than its
    CPU launch and (almost) never built more than ~2.5 years after it. The BIOS
    estimate is clamped into that window.
    """
    today = today or dt.date.today()
    notes = []
    if user_age is not None:
        return max(0.1, user_age), "user", notes

    yr = cpu_launch_year(spec.get("cpu"))
    hi = lo = None
    if yr:
        launch = dt.date(yr, 7, 1)
        hi = (today - launch).days / 365.25                    # cannot be older than the CPU
        lo = max(0.0, (today - dt.date(yr + 2, 12, 31)).days / 365.25)   # built within ~2.5y of launch
        if hi <= 0:
            hi = 0.3

    def years(d):
        return max(0.0, (today - d).days / 365.25)

    bios, osi = _iso(spec.get("bios_iso")), _iso(spec.get("os_install_iso"))
    est, src = None, None
    if bios:
        est, src = years(bios), "bios"
    elif osi:
        est, src = years(osi), "os"
    if osi and est is not None:
        est = max(est, years(osi))            # the device certainly existed when the OS was installed
    if est is None and hi is not None:
        est, src = max(lo or 0, hi - 0.75), "cpu"   # laptops show up ~9 months after the CPU launch
    if est is None:
        return 3.0, "assumed", ["لم نقدر نعرف عمر الجهاز (لا BIOS ولا تاريخ تثبيت ولا جيل معالج): افترضنا 3 سنين. اكتب العمر الحقيقي في الإعدادات المتقدمة."]

    if hi is not None and src in ("bios", "os"):
        if est < (lo or 0) - 0.3:
            notes.append(f"تاريخ {'الـ BIOS' if src == 'bios' else 'تثبيت النظام'} أحدث بكتير من جيل المعالج "
                         f"(معالج من {yr}): غالبًا اتحدّث/اتثبّت بعد الشراء، فعدّلنا العمر لنافذة جيل المعالج. "
                         "لو عارف سنة الشراء اكتبها في الإعدادات المتقدمة.")
            est, src = lo, "cpu"
        elif est > hi + 0.5:
            est, src = hi, "cpu"
    return max(0.1, est), src, notes


def estimate_hours(user_hours: Optional[float], bat: Optional[dict], spec: dict, age_years: float) -> Tuple[float, str]:
    """Daily on-time in hours: user > battery-report usage history > SMART power-on hours > assumed 6h."""
    if user_hours:
        return float(user_hours), "user"
    h = (bat or {}).get("usage_hours_per_day")
    if h:
        return float(h), "report"
    poh = (spec.get("disk") or {}).get("poh")
    if poh and poh > 200 and age_years >= 0.5:
        per_day = poh / (age_years * 365.25)
        if 0.3 <= per_day <= 24:
            return round(max(1.0, min(16.0, per_day)), 1), "smart"
    return 6.0, "assumed"
