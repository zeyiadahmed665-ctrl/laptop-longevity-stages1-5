"""Laptop Longevity Master - backend (engine + secure local API).

Real data flow:   collectors.py (reads THIS machine)  ->  analyze_core (engine)  ->  index.html
Uploaded files:   parsers.py (battery-report.html / dxdiag.txt)  ->  analyze_core
Run locally with start.bat / start.sh / `python app.py`. On a cloud host only the
analysis endpoints exist: a server can never read the visitor's computer.
"""
import os, re, sys, math, time, json, socket, platform, threading, webbrowser, zipfile, io, datetime as dt
from typing import Optional

# Data-science layer (NumPy / Pandas / Matplotlib). Graceful fallback: if the
# libraries are missing the app still starts and /api/analyze still returns the
# core score / remaining life / confidence (mc marked unavailable).
try:
    import numpy as np
    import analytics  # NumPy / Pandas / Matplotlib layer
    DS_AVAILABLE = True
except Exception:  # pragma: no cover - libraries not installed
    np = None
    analytics = None
    DS_AVAILABLE = False
try:
    from analysis import demo_analysis, demo_forecast_csv  # demo module (CSV history)
    DEMO_AVAILABLE = True
except Exception:  # pragma: no cover
    DEMO_AVAILABLE = False

    def demo_analysis(base_dir):
        return {"demo": True, "analysis": {"available": False, "stats": {}, "tables": {}},
                "charts": {}, "notes": ["NumPy/Pandas/Matplotlib غير متاحة."]}

    def demo_forecast_csv(base_dir):
        return "month,overall,battery,ssd\n"

from fastapi.concurrency import run_in_threadpool
from fastapi import FastAPI, UploadFile, File, Form, Request, HTTPException
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

import collectors
import history
import inference
import scanner
from parsers import decode, fl, parse_battery_report, parse_dxdiag

VERSION = "2.0"
FROZEN = bool(getattr(sys, "frozen", False))
BASE = getattr(sys, "_MEIPASS", None) if FROZEN else os.path.dirname(os.path.abspath(__file__))
IS_CLOUD = bool(os.environ.get("VERCEL") or os.environ.get("LLM_CLOUD"))

# ───────────────────────── security: the local agent only talks to local pages ─────────────────────────
LOCAL_ORIGIN_RE = r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$"
EXTRA_ORIGINS = [o.strip() for o in os.environ.get("LLM_ALLOWED_ORIGINS", "https://laptop-longevity-stages1-5.vercel.app,https://laptop-longevity-zeyaid.vercel.app").split(",") if o.strip()]

app = FastAPI(title="Laptop Longevity Master", version=VERSION)

import byte as byte_assistant
app.include_router(byte_assistant.router)
if IS_CLOUD:   # cloud: analysis endpoints only, no hardware access, nothing private to leak
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
else:          # local agent: a random website must not be able to read or trigger a scan
    app.add_middleware(CORSMiddleware, allow_origins=EXTRA_ORIGINS, allow_origin_regex=LOCAL_ORIGIN_RE,
                       allow_methods=["*"], allow_headers=["*"])


def _host_only(h: str) -> str:
    h = (h or "").strip()
    if h.startswith("["):
        return h[1:h.find("]")] if "]" in h else h
    return h.split(":")[0]


@app.middleware("http")
async def local_guard(request: Request, call_next):
    if not IS_CLOUD:
        if _host_only(request.headers.get("host")) not in ("127.0.0.1", "localhost", "::1"):   # DNS-rebinding defence
            return JSONResponse({"detail": "forbidden host"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and not (re.match(LOCAL_ORIGIN_RE, origin) or origin in EXTRA_ORIGINS):
            return JSONResponse({"detail": "origin not allowed"}, status_code=403)
    resp = await call_next(request)
    if request.headers.get("access-control-request-private-network"):
        resp.headers["Access-Control-Allow-Private-Network"] = "true"
    return resp


def guard_local():
    if IS_CLOUD:
        raise HTTPException(403, "الفحص الحقيقي للجهاز بيشتغل بس من الـ Agent المحلي (start.bat). "
                                 "النسخة السحابية مش بتقدر تقرا جهازك.")


def _linfit_slope(xs, ys):
    """Least-squares slope (per unit x) without NumPy — used when NumPy is absent."""
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def fit_battery_history(bat: dict):
    """Fit the REAL battery decay slope from capacity history (NumPy if present).

    Returns (slope_pct_per_month, n_points, span_days) or None when the
    history is too thin (< 3 points or < 30 days) to trust.
    Slope is in health-% points per month (negative = decaying).
    """
    hist = (bat or {}).get("history") or []
    design = (bat or {}).get("design")
    if len(hist) < 3 or not design:
        return None
    try:
        d0 = dt.date.fromisoformat(hist[0]["date"])
        d1 = dt.date.fromisoformat(hist[-1]["date"])
    except ValueError:
        return None
    span = (d1 - d0).days
    if span < 30:
        return None
    xs, ys = [], []
    for r in hist:
        try:
            d = dt.date.fromisoformat(r["date"])
        except ValueError:
            continue
        xs.append((d - d0).days / 30.44)
        ys.append(min(100.0, r["full"] / design * 100))
    if len(xs) < 3:
        return None
    if np is not None:
        slope = float(np.polyfit(xs, ys, 1)[0])
    else:
        slope = _linfit_slope(xs, ys)
    return (round(slope, 3), len(xs), span)


def cpu_class(name: str):
    n = (name or "").upper()
    m = re.search(r"\d{3,5}([A-Z]{1,2})\b", n)
    s = m.group(1) if m else ""
    if s in ("HX", "HK"):
        return 55, "HX/HK (أداء عالي)"
    if s in ("H", "HS", "HQ"):
        return 45, "H-Series (أداء)"
    if s == "P":
        return 28, "P-Series (متوازن)"
    if s in ("U", "G", "Y"):
        return (9, "Y-Series") if s == "Y" else (15, "U-Series (موفّر)")
    return 28, "معالج متوسط (تقدير)"



# ───────────────────────── Longevity engine ─────────────────────────
def score(f: float) -> float:
    """Consumed-life fraction f (1.0 = replacement threshold) -> 0..100 score (threshold = 40)."""
    return max(0.0, min(100.0, 100 - 60 * f))


def status(s: float) -> str:
    return "ok" if s >= 70 else "warn" if s >= 45 else "crit"


def fmt_date(months: float) -> str:
    return (dt.date.today() + dt.timedelta(days=max(0, months) * 30.44)).strftime("%Y-%m")


def analyze_core(bat, spec, p):
    today = dt.date.today()
    # Age: user value > BIOS/OS-install date clamped by the CPU-generation window (see inference.py)
    age_y, age_src, age_notes = inference.estimate_age(spec, p.get("age_years"), today)
    age_y = max(0.1, age_y)
    age_m = age_y * 12
    # Daily on-time: user > battery-report usage history > SMART power-on hours > assumption
    hours, hours_src = inference.estimate_hours(p.get("hours"), bat, spec, age_y)
    habit = p.get("habit") or "normal"
    dust = p.get("dust") or "normal"
    comps, notes = {}, list(age_notes)

    # --- Battery: exponential capacity decay  H(t)=100*exp(-lambda*t), threshold 70% ---
    h = None
    bat_src = "age"          # "history" when the slope is fitted from real history
    bat_slope = None         # health-% points lost per month, measured from history
    bat_hist_n = 0
    if bat and bat.get("design") and bat.get("full"):
        h = min(100.0, bat["full"] / bat["design"] * 100)
        lam_t = -math.log(max(h, 1) / 100) / age_m
        cyc = p.get("cycles") or bat.get("cycles")
        lam = lam_t
        if cyc:
            lam = 0.5 * lam_t + 0.5 * (-math.log(max(h, 1) / 100) / cyc) * (cyc / age_m)
        lam = max(lam, 0.0015) * {"always_plugged": 1.25, "normal": 1.0, "careful": 0.8}[habit]
        k = math.log(1 / 0.7)
        # Real history first: fit the decay slope from the capacity-history
        # table (needs >= 3 points over >= 30 days). Only then use it.
        fit = fit_battery_history(bat)
        if fit is not None:
            slope, bat_hist_n, _span = fit
            if -5.0 <= slope < -0.01 and h > 70:
                bat_src, bat_slope = "history", slope
                # linear extrapolation to 70%: remaining months, then r from it
                rem_hist = max(1.0, (h - 70) / (-slope))
                f_b = math.log(100 / max(h, 1)) / k
                comps["battery"] = {"f": f_b, "r": (1 - f_b) / rem_hist,
                                    "h": h, "cyc": cyc, "slope": slope,
                                    "source": "history", "history_n": bat_hist_n}
                notes.append(f"ميل البطارية مقاس من سجل السعة الفعلي "
                             f"({bat_hist_n} نقطة، {slope:.2f}%/شهر) بدل تقدير العمر.")
        if "battery" not in comps:
            comps["battery"] = {"f": math.log(100 / max(h, 1)) / k, "r": lam / k,
                                "h": h, "cyc": cyc, "slope": None,
                                "source": "age", "history_n": bat.get("history_n") or 0}
    else:
        if p.get("battery_expected", True):
            notes.append("لا توجد بيانات بطارية: ارفع battery-report.html لنتيجة أدق.")

    # --- Storage: TBW consumption (SSD/NVMe) or mechanical-age model (HDD) ---
    dkd = spec.get("disk") or {}
    st = p.get("storage") or dkd.get("type") or "ssd"
    free = p.get("free") if p.get("free") is not None else 30.0
    amp = 1 + max(0.0, 15 - free) / 30  # write amplification when drive is nearly full
    est = False
    tbw_src = rate_src = None
    if st == "hdd":
        f_s, r_s, tbw, wr = age_m / 72, (1 / 72) * (1 + hours / 24), None, None
    else:
        wp = dkd.get("wear")                              # drive-reported "percentage used" (real)
        wr = p.get("written")
        if wr is None and dkd.get("written_tb") is not None:
            wr = dkd["written_tb"]                        # real lifetime host writes (smartctl)
        tbw = p.get("tbw")
        tbw_src = "user" if tbw else None
        if tbw is None and wp is not None and wr and wp >= 5:
            tbw, tbw_src = wr / (wp / 100), "derived"     # real writes / real wear = real endurance
        if tbw is None:
            tbw, tbw_src = (300 if st == "nvme" else 150), "assumed"
        if wp is not None:
            wear = wp / 100
            if wr is None:
                wr, est = wear * tbw, True
        else:
            if wr is None:
                wr, est = 18 * hours / 6 * 30.44 * age_m / 1000, True
            wear = wr / tbw
        f_s = wear / 0.9
        r_s = max((wear / age_m * amp) / 0.9, 1 / 144)
        if dkd.get("rate_tb_month") and tbw:              # measured from our own scan history
            r_s, rate_src = max(dkd["rate_tb_month"] / tbw / 0.9, 1 / 240), "history"
    comps["ssd"] = {"f": f_s, "r": r_s, "tbw": tbw, "written": wr, "est": est, "type": st, "free": free,
                    "tbw_src": tbw_src, "rate_src": rate_src}
    dk0 = dkd
    if dk0.get("errors"):
        notes.append("⚠ القرص سجّل أخطاء قراءة/كتابة: خد نسخة احتياطية فورًا.")
    if (dk0.get("temp") or 0) >= 60:
        notes.append(f"⚠ حرارة القرص {dk0['temp']}°C عالية.")
    if dk0.get("smart_predict") is True:
        notes.append("⚠ SMART يتوقع فشل القرص (PredictFailure): انسخ بياناتك فورًا وبدّل القرص.")
    if dk0.get("drive_status") and dk0["drive_status"] not in ("OK", "Ok"):
        notes.append(f"⚠ حالة القرص حسب النظام: {dk0['drive_status']}.")

    # --- Thermal / silicon stress ---
    # A measured temperature only ADJUSTS the model stress score; when no
    # sensor reports a temperature, thermal stays a pure model estimate
    # (never an invented CPU temperature).
    tdp, cls = cpu_class(spec.get("cpu", ""))
    dmul = {"low": 0, "normal": 8, "high": 18}[dust]
    temp_c = spec.get("thermal_zone_c")
    temp_adj = 0
    if temp_c is not None:
        temp_adj = 12 if temp_c >= 80 else 7 if temp_c >= 70 else 3 if temp_c >= 60 else 0 if temp_c >= 50 else -3
    stress = min(100.0, max(0.0, tdp / 65 * 45 + age_m / 12 * 5 + hours * 1.8 + dmul + temp_adj))
    L = max(36.0, 144 * (1 - stress / 140))
    comps["thermal"] = {"f": age_m / L, "r": 1 / L, "stress": stress,
                        "temp_c": temp_c, "temp_adj": temp_adj,
                        "temp_source": "measured" if temp_c is not None else "estimated"}
    pm = (p["paste_age_years"] if p.get("paste_age_years") is not None else age_y) * 12
    dk = {"low": 0, "normal": .1, "high": .3}[dust]
    paste_rem = 48 / (1 + (tdp - 15) / 70 + (hours - 6) / 24 + dk) - pm
    fan_rem = 72 / (1 + hours / 16 + dk * 1.3) - age_m

    # --- Performance obsolescence (RAM / cores) ---
    ram = spec.get("ram_gb") or 8
    cores = spec.get("cores") or 4
    phys = spec.get("cores_physical")
    Lp = 12 if ram <= 4 else 36 if ram <= 8 else 66 if ram <= 16 else 96 if ram <= 32 else 120
    if phys:      # physical cores are the honest measure (threads inflate the count)
        Lp *= 0.6 if phys <= 2 else 1.15 if phys >= 6 else 1
    else:
        Lp *= 0.6 if cores <= 2 else 1.15 if cores >= 8 else 1
    comps["perf"] = {"f": age_m / Lp, "r": 1 / Lp}

    for c in comps.values():
        c["score"] = score(c["f"])
        c["rem"] = max(0.0, (1 - c["f"]) / c["r"])

    W = {"battery": .30, "ssd": .25, "thermal": .25, "perf": .20}
    W = {k: w for k, w in W.items() if k in comps}
    tw = sum(W.values())
    W = {k: w / tw for k, w in W.items()}
    keys = list(W)
    if np is not None:
        w_vec = np.array([W[k] for k in keys])
        overall = float(w_vec @ np.array([comps[k]["score"] for k in keys]))  # weighted dot product
        rems = np.array([comps[k]["rem"] for k in keys])
        remaining = float(0.6 * rems.min() + 0.4 * rems.mean())
    else:  # pure-Python fallback: identical formula, no NumPy
        w_vec = None
        overall = sum(W[k] * comps[k]["score"] for k in keys)
        _rems = [comps[k]["rem"] for k in keys]
        remaining = 0.6 * min(_rems) + 0.4 * (sum(_rems) / len(_rems))

    # --- confidence ---
    conf = 40
    conf += 20 if h is not None else 0
    conf += 10 if comps.get("battery", {}).get("cyc") else 0
    conf += 8 if spec.get("cpu") else 0
    conf += {"user": 8, "bios": 6, "os": 4, "cpu": 4, "assumed": 0}[age_src]
    conf += 6 if (p.get("written") is not None or dkd.get("written_tb") is not None) else 0
    conf += 4 if (p.get("tbw") or tbw_src == "derived") else 0
    conf += 4 if bat_src == "history" else 0
    conf += 5 if dkd.get("wear") is not None else 0
    conf += 3 if hours_src in ("user", "report", "smart") else 0
    conf = min(95, conf)
    spread = 0.1 + 0.9 * (1 - conf / 100)

    def risk(name, m, why):
        m = max(0.0, m)
        sev = "crit" if m <= 3 else "warn" if m <= 12 else "ok"
        return {"name": name, "months": round(m, 1), "lo": round(m * (1 - spread), 1), "hi": round(m * (1 + spread), 1),
                "from": fmt_date(m * (1 - spread)),
                "to": fmt_date(m * (1 + spread)), "sev": sev, "why": why}

    # Risks only from measured bases. Thermal-paste / fan / silicon
    # lifespan and "90% SSD life" dates are model inventions when wear or
    # temperature was not measured, so they are never presented as risks.
    risks = []
    if "battery" in comps:
        bat_name = ("البطارية أقل من حد الاستبدال (70%)" if h <= 70
                    else "البطارية (تصل 70% سعة)")
        risks.append(risk(bat_name, comps["battery"]["rem"], f"صحة مقاسة حالية {h:.1f}%"))
    wear_measured = (spec.get("disk") or {}).get("wear") is not None
    if wear_measured:
        risks.append(risk("استهلاك القرص (Wear مقاس)", comps["ssd"]["rem"],
                          f"Wear مقاس {(spec.get('disk') or {}).get('wear')}%"))
    if (spec.get("disk") or {}).get("smart_predict") is True:
        risks.append(risk("SMART يتوقع فشل القرص", 0, "PredictFailure مقاس من النظام"))
    if temp_c is not None and temp_c >= 85:
        risks.append(risk("حرارة معالج مرتفعة (مقاسة)", 0, f"حرارة مقاسة {temp_c:.1f}°C"))

    # --- cards ---
    gp = spec.get("gpus") or []
    disc = any(re.search(r"NVIDIA|GeForce|RTX|GTX|Radeon RX|Radeon Pro", g, re.I) for g in gp) or spec.get("vram_gb", 0) >= 2
    cs = {"cpu": 0.6 * comps["thermal"]["score"] + 0.4 * comps["perf"]["score"],
          "gpu": score(comps["thermal"]["f"] * (1.1 if disc else 0.9)),
          "ram": comps["perf"]["score"]}
    cards = [
        {"key": "cpu", "title": "المعالج", "value": spec.get("cpu") or "غير معروف", "score": cs["cpu"],
         "note": f"{cls} · ~{tdp}W · " + (f"{phys} نواة / {cores} Thread" if phys else f"{cores} نواة/Thread")},
        {"key": "gpu", "title": "كارت الشاشة", "value": " + ".join(gp) or "غير معروف", "score": cs["gpu"],
         "note": ("منفصل" if disc else "مدمج") + f" · VRAM {spec.get('vram_gb', 0)} GB"},
        {"key": "ram", "title": "الرامات", "value": f"{ram} GB", "score": cs["ram"],
         "note": f"متاح {spec['ram_avail_gb']} GB" if spec.get("ram_avail_gb") else "من dxdiag"},
        {"key": "ssd", "title": "التخزين", "value": st.upper(), "score": comps["ssd"]["score"],
         "note": f"فاضي {free:g}%" + (f" · كتابة {wr:.1f}TB من {tbw:.0f}TB" + (" (تقدير)" if est else "") if (wr and tbw) else "")},
        {"key": "thermal", "title": "الحرارة", "value": f"{stress:.0f}/100", "score": 100 - stress,
         "note": (f"حرارة مقاسة {temp_c:.1f}°C" if temp_c is not None else "الحرارة غير متاحة — لا يوجد مستشعر مقاس")}]
    if "battery" in comps:
        cards.insert(3, {"key": "battery", "title": "البطارية", "value": f"{h:.1f}% صحة",
                         "score": comps["battery"]["score"],
                         "health_percent": round(h, 1),
                         "note": f"{bat['full']:.0f}/{bat['design']:.0f} {bat.get('unit', 'mWh')} · {comps['battery']['cyc'] or '—'} دورة"})
    for c in cards:
        c["score"] = round(c["score"], 1)
        c["status"] = status(c["score"])

    # --- degradation trajectory (60 months) ---
    if np is not None:
        mo = np.arange(61)
        F = np.array([comps[k]["f"] for k in keys])[:, None]       # consumed life now      (k, 1)
        R = np.array([comps[k]["r"] for k in keys])[:, None]       # consumption per month  (k, 1)
        cons = F + R * mo[None, :]                                  # broadcast -> (k, 61)
        overall_curve = w_vec @ np.clip(100 - 60 * cons, 0, 100)    # weighted score per month
        ssd_i = keys.index("ssd")
        curve = {"months": mo.tolist(),
                 "overall": np.round(overall_curve, 1).tolist(),
                 "ssd": np.round(np.clip(100 - 90 * cons[ssd_i], 0, 100), 1).tolist(),
                 "threshold": 40}
        if "battery" in comps:
            b = comps["battery"]
            curve["battery"] = np.round(np.minimum(100 * 0.7 ** (b["f"] + b["r"] * mo), 100), 1).tolist()
    else:  # pure-Python fallback: identical formula, no NumPy
        mo = list(range(61))
        curve = {"months": mo,
                 "overall": [round(sum(W[k] * score(comps[k]["f"] + comps[k]["r"] * m) for k in keys), 1) for m in mo],
                 "ssd": [round(max(0, 100 - 90 * (comps["ssd"]["f"] + comps["ssd"]["r"] * m)), 1) for m in mo],
                 "threshold": 40}
        if "battery" in comps:
            b = comps["battery"]
            curve["battery"] = [round(min(100, 100 * 0.7 ** (b["f"] + b["r"] * m)), 1) for m in mo]

    # --- Monte-Carlo (NumPy) on the same wear model ---
    model = {"keys": keys, "f": [round(float(comps[k]["f"]), 4) for k in keys],
             "r": [round(float(comps[k]["r"]), 5) for k in keys], "confidence": conf}
    if DS_AVAILABLE:
        mc = analytics.mc_summary(model)
    else:
        mc = {"available": False, "n": 0, "p10": None, "p50": None, "p90": None,
              "mean": None, "std": None, "prob12": None, "prob24": None, "prob36": None,
              "hist": {"x": [], "y": []}}

    # --- action plan ---
    A = []
    def add(i, title, detail, prio): A.append({"id": i, "title": title, "detail": detail, "prio": prio})
    if "battery" in comps:
        if h <= 70:
            add("bat-rep", "استبدل البطارية في أقرب وقت — الصحة الحالية أقل من حد الاستبدال.",
                f"الصحة الحالية {h:.1f}%، وحد الاستبدال 70%.", "high")
        elif h <= 75:
            add("bat-rep", f"جهّز بطارية بديلة خلال {max(1, round(comps['battery']['rem']))} شهر",
                "السعة قربت من حد الاستبدال (70%).", "high")
        if habit != "careful":
            add("bat-80", "حدّد الشحن عند 80% (Battery Limit من BIOS/برنامج الشركة)",
                "الشحن الكامل والحرارة العالية هما أكبر سبب لتآكل ليثيوم-أيون.", "high" if h < 90 else "med")
        if habit == "always_plugged":
            add("bat-unplug", "اشتغل على البطارية بين 20% و80% بدل التوصيل الدائم", "يقلل الإجهاد الكيميائي.", "med")
    if st == "hdd":
        add("hdd", "ترقية لـ SSD", "أكبر تحسين في السرعة والعمر والمتانة.", "high")
    if free < 15:
        add("free", "فضّي 15% على الأقل من مساحة التخزين",
            "المساحة الممتلئة تزوّد Write Amplification وتسرّع استهلاك الـ SSD.", "high")
    # Paste/fan advice only when a MEASURED temperature is high; no
    # replacement-date predictions from an age model.
    if temp_c is not None and temp_c >= 90:
        add("paste", "حرارة المعالج المقاسة مرتفعة جدًا — نضّف المراوح والمداخل وفكّر في تغيير المعجون الحراري",
            f"الحرارة المقاسة {temp_c:.1f}°C أثناء الفحص.", "high")
    elif temp_c is not None and temp_c >= 80:
        add("fan", "حرارة المعالج المقاسة مرتفعة — افحص المراوح والمداخل من الغبار وحسّن التهوية",
            f"الحرارة المقاسة {temp_c:.1f}°C أثناء الفحص.", "med")
    if ram <= 8:
        add("ram", "زوّد الرامات إلى 16GB (لو الجهاز يسمح)", "تقلل ضغط التخزين (Paging) وتطوّل مدة الاستخدام.", "med")
    if tdp >= 45 or hours > 9:
        add("cool", "استخدم Cooling Pad وارفع اللاب عن الأسطح الناعمة", "المعالج بفئة استهلاك عالي أو ساعات تشغيل طويلة.", "med")
    if (spec.get("uptime_h") or 0) > 168:
        add("reboot", "اعمل Restart (الجهاز شغّال من أكتر من أسبوع)", "يحرر الذاكرة ويطبّق التحديثات.", "low")
    if dk0.get("errors"):
        add("disk-err", "انسخ بياناتك المهمة الآن وافحص القرص (chkdsk / CrystalDiskInfo)",
            f"القرص سجّل {dk0['errors']} خطأ قراءة/كتابة.", "high")
    if dk0.get("smart_predict") is True:
        add("disk-smart", "بدّل القرص فورًا — SMART يتوقع الفشل",
            "PredictFailure = true من MSStorageDriver_FailurePredictStatus. انسخ كل بياناتك أولًا.", "high")
    add("bkp", "خد نسخة احتياطية دورية للملفات المهمة", "أي قرص قد يفشل قبل التوقعات.", "low")

    ev = []

    def E(k, v, real, src=None):
        ev.append({"k": k, "v": str(v), "real": bool(real), "src": src})

    hw_src = {"windows": "PowerShell / CIM", "linux": "/proc + /sys", "macos": "sysctl / system_profiler"}.get(
        spec.get("os_kind"), "dxdiag" if spec.get("cpu") else None)
    if h is not None:
        bsrc = (bat or {}).get("source") or "battery-report"
        E("سعة البطارية", f"{bat['full']:.0f} / {bat['design']:.0f} {bat.get('unit', 'mWh')}", True, bsrc)
        E("دورات الشحن", comps["battery"]["cyc"] or "غير متاح", comps["battery"]["cyc"], bsrc)
        if bat_src == "history":
            E("ميل تدهور البطارية", f"{bat_slope:.2f}%/شهر — من سجل السعة ({bat_hist_n} نقطة)", True, "سجل السعة")
        else:
            E("ميل تدهور البطارية", "تقدير من العمر (لا يوجد سجل سعة كافٍ)", False)
        if (bat or {}).get("usage_days"):
            E("المدة اللي يغطيها سجل استخدام البطارية", f"{bat['usage_days']} يوم", True, "battery-report")
    E("المعالج", spec.get("cpu") or "غير متاح", spec.get("cpu"), hw_src)
    ram_txt = f"{ram} GB" + (f" · {spec['ram_type']}" if spec.get("ram_type") else "") + \
        (f" @ {spec['ram_speed']} MT/s" if spec.get("ram_speed") else "")
    E("الرامات", ram_txt, spec.get("ram_gb"), hw_src)
    if gp:
        E("كارت الشاشة", " + ".join(gp) + (f" · VRAM {spec['vram_gb']} GB" if spec.get("vram_gb") else ""), True,
          "nvidia-smi" if spec.get("gpu_temp_c") is not None else hw_src)
    age_lbl = {"user": "إدخال المستخدم", "bios": "تاريخ الـ BIOS", "os": "تاريخ تثبيت النظام",
               "cpu": "استنتاج من جيل المعالج", "assumed": None}[age_src]
    E("عمر الجهاز", f"{age_y:.1f} سنة" + (" (افتراض)" if age_src == "assumed" else ""),
      age_src in ("user", "bios", "os"), age_lbl)
    E("نوع التخزين", (st.upper() + (f" — {dkd['name']}" if dkd.get("name") else "")), bool(dkd.get("type")), hw_src if dkd.get("type") else None)
    drv_src = "smartctl" if spec.get("smartctl") else "Get-StorageReliabilityCounter" if spec.get("os_kind") == "windows" else "drive"
    if dkd.get("wear") is not None:
        E("استهلاك التخزين (Wear)", f"{dkd['wear']}%", True, drv_src)
    else:
        E("استهلاك التخزين (Wear)", "غير متاح — الكتابة تقدير من العمر والاستخدام", False)
    if dkd.get("written_tb") is not None:
        E("إجمالي الكتابة على القرص", f"{dkd['written_tb']} TB", True, "smartctl")
    if tbw_src == "derived":
        E("عمر الكتابة للقرص (TBW)", f"~{tbw:.0f} TB (الكتابة الفعلية ÷ نسبة الاستهلاك)", True, "مشتق من قراءتين")
    elif tbw_src == "assumed":
        E("عمر الكتابة للقرص (TBW)", f"{tbw:g} TB (افتراض حسب النوع)", False)
    if rate_src == "history":
        E("معدل الكتابة الفعلي", f"{dkd['rate_tb_month']} TB/شهر", True, "سجل الفحوصات المحلي")
    if dkd.get("poh") is not None:
        E("ساعات تشغيل القرص", f"{dkd['poh']} ساعة", True, drv_src)
    if dkd.get("temp"):
        E("حرارة القرص", f"{dkd['temp']}°C", True, drv_src)
    if dkd.get("smart_predict") is not None:
        E("SMART PredictFailure", "نعم — متوقع فشل" if dkd["smart_predict"] else "لا", True, drv_src)
    else:
        E("SMART PredictFailure", "غير متاح" + (" (يلزم تشغيل كـ Administrator)" if spec.get("os_kind") == "windows" else ""), False)
    if dkd.get("drive_status"):
        E("حالة القرص (Win32_DiskDrive)", dkd["drive_status"], True, "Win32_DiskDrive")
    if temp_c is not None:
        E("حرارة الجهاز (Thermal Zone)", f"{temp_c:.1f}°C — مقاسة لحظة الفحص", True, spec.get("thermal_zone_src"))
    else:
        E("حرارة الجهاز (Thermal Zone)", "غير متاح — الحرارة تقدير من فئة المعالج", False)
    if spec.get("gpu_temp_c") is not None:
        E("حرارة كارت الشاشة", f"{spec['gpu_temp_c']}°C", True, "nvidia-smi")
    live = spec.get("live") or {}
    if live.get("cpu_percent") is not None:
        E("حمل المعالج الآن (CPU %)", f"{live['cpu_percent']}%", True, "psutil")
    if live.get("cpu_freq_ghz") is not None:
        E("تردد المعالج الآن", f"{live['cpu_freq_ghz']} GHz", True, "psutil")
    if live.get("battery_percent") is not None:
        E("شحن البطارية الآن", f"{live['battery_percent']}%"
          + (" (متصل بالشاحن)" if live.get("plugged") else " (على البطارية)"), True, "psutil")
    if live.get("disk_write_gb") is not None:
        E("قراءة/كتابة القرص (منذ التشغيل)", f"{live.get('disk_read_gb')} / {live.get('disk_write_gb')} GB", True, "psutil")
    hrs_lbl = {"user": "إدخال المستخدم", "report": "سجل استخدام البطارية", "smart": "ساعات تشغيل القرص ÷ العمر", "assumed": None}[hours_src]
    E("ساعات التشغيل يوميًا", f"{hours:g}" + (" (افتراض)" if hours_src == "assumed" else ""), hours_src != "assumed", hrs_lbl)
    E("مساحة التخزين الفاضية", f"{free:g}%" + ("" if p.get("free") is not None else " (افتراض)"),
      p.get("free") is not None, "psutil" if spec.get("free_pct") is not None else None)
    # No paste/fan/silicon remaining-life rows: unmeasurable predictions
    # are not presented, even labelled as a model.
    measured_n = sum(1 for e in ev if e["real"])
    measured_pct = round(100 * measured_n / len(ev), 1) if ev else 0.0

    # Overall Health from measured hardware-HEALTH indicators only
    # (battery health, disk wear, SMART) — mirrors frontend scanReport.js.
    # RAM capacity/free space are capacity indicators and CPU temperature
    # is an operating condition; none of them count toward health.
    # With <2 health indicators the score is null (insufficient data).
    def _interp(points, x):
        if x <= points[0][0]:
            return points[0][1]
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            if x <= x1:
                return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
        return points[-1][1]
    _measured = {}
    if h is not None:
        _measured["battery"] = (0.55, max(0.0, min(100.0, 100 - 60 * math.log(100 / max(h, 1)) / math.log(100 / 70))),
                                f"measured battery health {h:.1f}%")
    _wear = (spec.get("disk") or {}).get("wear")
    _free = p.get("free")
    if (spec.get("disk") or {}).get("smart_predict") is True:
        _measured["storage"] = (0.45, 10.0, "SMART failure predicted (measured)")
    elif _wear is not None:
        _measured["storage"] = (0.45, max(0.0, min(100.0, 100 - 60 * (_wear / 90))),
                                f"measured disk wear {_wear}%")
    _capacity = {}
    if spec.get("ram_gb") and not p.get("ram_estimated"):
        _capacity["ram"] = {"score": round(_interp([(2, 20), (4, 35), (8, 60), (12, 75), (16, 90), (32, 100)], spec["ram_gb"])),
                            "basis": f"measured RAM capacity {spec['ram_gb']} GB (capacity/performance, not health)"}
    if _free is not None:
        _capacity["storage_free"] = {"score": round(_interp([(0, 10), (5, 35), (10, 60), (15, 80), (25, 95), (50, 100)], _free)),
                                     "free_pct": _free, "warning": _free < 10,
                                     "basis": "measured free space (capacity warning, not disk health)"}
    _operating = {}
    if temp_c is not None:
        _operating["cpu_temperature"] = {"temp_c": temp_c,
            "score": round(_interp([(40, 100), (60, 95), (70, 85), (80, 65), (90, 40), (100, 15)], temp_c)),
            "basis": "measured operating condition at scan time, not long-term health"}
    if len(_measured) >= 2:
        _tw = sum(w for w, _, _ in _measured.values())
        health_score = round(sum(w * sc for w, sc, _ in _measured.values()) / _tw, 1)
        health = {"score": health_score, "status": status(health_score), "insufficient": False,
                  "measured_components": sorted(_measured),
                  "basis": [{"component": k, "score": round(sc), "basis": b}
                            for k, (_, sc, b) in sorted(_measured.items())],
                  "health_indicators": sorted(_measured),
                  "capacity_indicators": _capacity, "operating_conditions": _operating,
                  "explanation": "Overall Health from measured hardware-health indicators only (battery health, disk wear, SMART). RAM capacity/free space (capacity) and temperature (operating condition) are excluded."}
    else:
        health_score = None
        health = {"score": None, "status": "unavailable", "insufficient": True,
                  "measured_components": sorted(_measured),
                  "basis": [{"component": k, "score": round(sc), "basis": b}
                            for k, (_, sc, b) in sorted(_measured.items())],
                  "health_indicators": sorted(_measured),
                  "capacity_indicators": _capacity, "operating_conditions": _operating,
                  "explanation": "Not enough measured hardware-health indicators for an Overall Health Score (needs at least two of: battery health, disk wear, SMART). RAM capacity, free space and temperature do not count as health."}
    return {"evidence": ev, "measured_pct": measured_pct, "health": health,
            "score": health_score, "status": health["status"],
            "model_score_estimate": round(overall, 1),
            "remaining_months": round(remaining, 1),
            "remaining_years": round(remaining / 12, 1), "useful_until": fmt_date(remaining),
            "confidence": conf, "age_years": round(age_y, 1), "age_source": age_src,
            "device": spec.get("model") or spec.get("os") or "", "cards": cards, "risks": risks,
            "curve": curve, "actions": A, "notes": notes, "model": model, "mc": mc,
            "hours_per_day": round(hours, 1), "hours_source": hours_src, "age_source_label": age_lbl}



# ───────────────────────── API ─────────────────────────
def build_device_info(spec: dict, bat: Optional[dict]) -> list:
    """Human-readable 'device passport': only what was really read, each with its source."""
    dk = spec.get("disk") or {}
    rows = []

    def add(k, v, src=None):
        if v not in (None, "", [], 0):
            rows.append({"k": k, "v": str(v), "src": src})
    add("الموديل", spec.get("model"))
    add("النظام", spec.get("os"))
    add("المعالج", spec.get("cpu"))
    if spec.get("cores"):
        add("الأنوية", f"{spec.get('cores_physical') or '?'} فعلية / {spec['cores']} منطقية" + (f" · حتى {spec['ghz']} GHz" if spec.get("ghz") else ""))
    add("كارت الشاشة", " + ".join(spec.get("gpus") or []) + (f" · {spec['vram_gb']} GB VRAM" if spec.get("vram_gb") else ""))
    if spec.get("ram_gb"):
        add("الرامات", f"{spec['ram_gb']} GB" + (f" {spec['ram_type']}" if spec.get("ram_type") else "") +
            (f" @ {spec['ram_speed']} MT/s" if spec.get("ram_speed") else "") +
            (f" · {spec['ram_modules']} شريحة" if spec.get("ram_modules") else ""))
    if dk:
        add("القرص", f"{(dk.get('type') or '').upper()} {dk.get('name') or ''}".strip() + (f" · {dk['size_gb']} GB" if dk.get("size_gb") else ""))
    if bat:
        add("البطارية", f"{bat['full']:.0f}/{bat['design']:.0f} {bat.get('unit', 'mWh')} · {int(bat['cycles']) if bat.get('cycles') else '—'} دورة"
            + (f" · {bat['chemistry']}" if bat.get("chemistry") else ""))
    add("تاريخ الـ BIOS", spec.get("bios_iso"))
    add("تاريخ تثبيت النظام", spec.get("os_install_iso"))
    return rows


def agent_info(spec: dict) -> dict:
    return {"os": spec.get("os_kind"), "admin": bool(spec.get("is_admin")), "smartctl": bool(spec.get("smartctl")),
            "seconds": spec.get("scan_seconds"), "version": VERSION, "mode": "local",
            "time": dt.datetime.now().replace(microsecond=0).isoformat()}


def clean_gpu(raw: str) -> str:
    """WebGL 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3050 Ti (0x000025A0) Direct3D11 vs_5_0 ps_5_0, D3D11)' -> readable name."""
    t = (raw or "").strip()
    m = re.match(r"^ANGLE \((.*)\)$", t)
    if m:
        parts = [x.strip() for x in m.group(1).split(", ")]
        t = parts[1] if len(parts) >= 2 else parts[0]
    t = re.sub(r"\(0x[0-9A-Fa-f]+\)", "", t)
    t = re.sub(r"\s*(Direct3D\d*\S*|OpenGL\S*|vs_\d_\d|ps_\d_\d)", "", t)
    t = t.replace("ANGLE Metal Renderer:", "")
    return re.sub(r"\s+", " ", t).strip()[:90]


def _habit(v): return v if v in ("always_plugged", "normal", "careful") else "normal"
def _dust(v): return v if v in ("low", "normal", "high") else "normal"


FRONTEND_DIST = os.path.join(BASE, "frontend", "dist")

@app.get("/")
def index():
    # New React frontend when built; legacy page otherwise.
    built = os.path.join(FRONTEND_DIST, "index.html")
    return FileResponse(built if os.path.exists(built) else os.path.join(BASE, "legacy.html"))


@app.get("/assets/{path:path}")
def frontend_assets(path: str):
    root = os.path.realpath(os.path.join(FRONTEND_DIST, "assets"))
    fp = os.path.realpath(os.path.join(root, path))
    if (fp == root or fp.startswith(root + os.sep)) and os.path.isfile(fp):
        return FileResponse(fp)
    raise HTTPException(404, "Not found")


@app.get("/guide")
def guide():
    return FileResponse(os.path.join(BASE, "guide.html"))


@app.get("/api/health")
def api_health():
    return {"ok": True, "mode": "cloud" if IS_CLOUD else "local", "os": platform.system(),
            "admin": False if IS_CLOUD else collectors.is_admin(), "version": VERSION,
            "frontend": "react" if os.path.exists(os.path.join(FRONTEND_DIST, "index.html")) else "legacy"}


@app.get("/api/local")
def api_local():
    """Quick live readings of the machine running the server (kept for compatibility)."""
    guard_local()
    spec = collectors.base_specs()
    return {k: spec.get(k) for k in ("cpu", "cores", "ram_gb", "free_pct", "os", "uptime_h", "live", "thermal_zone_c") if k in spec}


_LAST_DEVICE_ID = {"id": None}


def _current_device_id() -> Optional[str]:
    return _LAST_DEVICE_ID["id"] or collectors.quick_device_id()


@app.get("/api/history")
def api_history():
    guard_local()
    dev = _current_device_id()
    snaps = history.load(dev)
    return {"device": dev, "snapshots": snaps[-60:], "summary": history.summary(snaps, False)}


@app.get("/api/history/trend")
def api_history_trend():
    """Small browser-friendly trend payload for the local history dashboard."""
    guard_local()
    dev = _current_device_id()
    snaps = history.load(dev)
    return {"device": dev, "summary": history.summary(snaps, False),
            "points": history.trend(snaps)}


@app.delete("/api/history")
def api_history_clear():
    guard_local()
    return {"removed": history.clear(_current_device_id())}


@app.post("/api/report")
async def api_report(request: Request):
    """Pandas tables + Matplotlib charts for a previously computed result."""
    if not DS_AVAILABLE:
        raise HTTPException(503, "NumPy/Pandas/Matplotlib غير متثبتة على السيرفر.")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid request body.")
    if not isinstance(body, dict):
        raise HTTPException(400, "Invalid request body.")
    # Backward compatible: old clients send the analysis directly (Arabic
    # labels); new clients may send {"lang": "en"|"ar", "analysis": {...}}
    # or ?lang=en.
    lang = request.query_params.get("lang") or "ar"
    if isinstance(body, dict) and "analysis" in body:
        lang = body.get("lang") or lang
        body = body["analysis"]
    if lang not in ("en", "ar"):
        lang = "ar"
    if not all(k in body for k in ("cards", "risks", "evidence", "curve", "model")):
        raise HTTPException(400, "Incomplete analysis: run a scan first, then export.")
    try:
        return await run_in_threadpool(analytics.build_report, body, lang)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(400, "Malformed analysis data: run a scan first, then export.")


@app.post("/api/report.zip")
async def api_report_zip(request: Request):
    if not DS_AVAILABLE:
        raise HTTPException(503, "NumPy/Pandas/Matplotlib غير متثبتة على السيرفر.")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid request body.")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Invalid request body.")
    if not all(k in payload for k in ("cards", "risks", "evidence", "curve", "model")):
        raise HTTPException(400, "Incomplete analysis: run a scan first, then export.")
    try:
        data = await run_in_threadpool(analytics.build_zip, payload)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(400, "Malformed analysis data: run a scan first, then export.")
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": "attachment; filename=laptop-longevity-report.zip"})


@app.get("/api/demo-analysis")
def api_demo_analysis():
    """No-upload demo from data/sample_history.csv — SAMPLE data, not this device."""
    return demo_analysis(BASE)


@app.get("/api/export/csv")
def api_export_csv():
    csv_text = demo_forecast_csv(BASE)
    return Response(content=csv_text, media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=longevity-forecast.csv"})


@app.get("/download/agent.zip")
def download_agent():
    """The whole project as a zip, so the hosted page can hand someone the local agent."""
    names = ["app.py", "collectors.py", "parsers.py", "inference.py", "history.py", "scanner.py", "analytics.py", "analysis.py",
             "demo.py", "index.html", "guide.html", "requirements.txt", "start.bat", "start.sh", "build_exe.bat",
             "README.md", "data/sample_history.csv", "data/known_bad_hashes.txt"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            fp = os.path.join(BASE, n)
            if os.path.exists(fp):
                z.write(fp, "laptop-longevity/" + n)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": "attachment; filename=laptop-longevity-agent.zip"})


# ── Public website + local Full Scanner ──────────────────────────────────
# Downloads are plain scripts the visitor launches manually; nothing runs
# silently. Results reach the website only via the scanner's localhost
# pairing-token endpoint, and are uploaded here only with explicit consent.
_SCANNER_FILES = {
    "full_scanner.py": "text/x-python",
    "full-scanner-linux.sh": "application/x-sh",
    "full-scanner-windows.bat": "application/octet-stream",
    "full-scanner-macos.command": "application/x-sh",
    # One-file app+agent installers (per-user, no admin; agent and full
    # local app embedded, protocol handler registered -- nothing runs
    # silently from the website, first install is one double-click).
    "install-agent-linux.sh": "application/x-sh",
    "install-agent-windows.bat": "application/octet-stream",
    "install-agent-macos.command": "application/x-sh",
}


@app.get("/download/{name}")
def download_scanner(name: str):
    if name not in _SCANNER_FILES:
        raise HTTPException(404, "not found")
    fp = os.path.join(BASE, "scanner_downloads", name)
    if not os.path.isfile(fp):
        raise HTTPException(404, "not found")
    return FileResponse(fp, media_type=_SCANNER_FILES[name], filename=name)


@app.post("/api/full-scan-report")
async def full_scan_report(request: Request):
    """Consented upload of a Full Scanner result. Validated + sanitized,
    never stored, no identifiers accepted. The website keeps the report
    locally (IndexedDB) by default; this endpoint only runs when the user
    explicitly approves uploading for server-side insights."""
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "bad json")
    if not isinstance(data, dict) or data.get("consent") is not True:
        raise HTTPException(400, "explicit consent required")
    rep = data.get("report")
    if not isinstance(rep, dict) or rep.get("scanner") != "laptop-longevity-full-scanner":
        raise HTTPException(400, "invalid report")
    if len(json.dumps(rep)) > 16384:
        raise HTTPException(413, "report too large")
    def num(k, lo, hi, src=None):
        src = rep if src is None else src
        v = src.get(k)
        if v is None:
            return None
        # bool is an int subclass; strings/out-of-range are invalid data, not
        # silently-dropped fields.
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise HTTPException(400, f"invalid field: {k}")
        return float(v)
    def text(k, limit, src=None):
        src = rep if src is None else src
        v = src.get(k)
        if v is None:
            return None
        if not isinstance(v, str):
            raise HTTPException(400, f"invalid field: {k}")
        return v[:limit]
    bat = rep.get("battery") if isinstance(rep.get("battery"), dict) else {}
    if rep.get("battery") is not None and not isinstance(rep.get("battery"), dict):
        raise HTTPException(400, "invalid field: battery")
    disk_in = rep.get("disk") if isinstance(rep.get("disk"), dict) else {}
    if rep.get("disk") is not None and not isinstance(rep.get("disk"), dict):
        raise HTTPException(400, "invalid field: disk")
    gpus_in = rep.get("gpus") if isinstance(rep.get("gpus"), list) else []
    if rep.get("gpus") is not None and not isinstance(rep.get("gpus"), list):
        raise HTTPException(400, "invalid field: gpus")
    gpus = []
    for g in gpus_in[:4]:
        if not isinstance(g, dict):
            raise HTTPException(400, "invalid field: gpus")
        gpus.append({"name": text("name", 120, g), "vram_gb": num("vram_gb", 0, 256, g),
                     "temp_c": num("temp_c", 0, 125, g)})
    smart_ok = disk_in.get("smart_ok")
    if smart_ok is not None and not isinstance(smart_ok, bool):
        raise HTTPException(400, "invalid field: disk.smart_ok")
    clean = {
        "os": text("os", 30) or "", "os_release": text("os_release", 60),
        "arch": text("arch", 20) or "", "model": text("model", 120),
        "cpu_model": text("cpu_model", 120),
        "cpu_cores_logical": num("cpu_cores_logical", 1, 512),
        "cpu_cores_physical": num("cpu_cores_physical", 1, 512),
        "cpu_temp_c": num("cpu_temp_c", 0, 125),
        "ram_gb": num("ram_gb", 0.25, 2048),
        "ram_modules": num("ram_modules", 1, 64), "ram_type": text("ram_type", 16),
        "ram_speed_mhz": num("ram_speed_mhz", 100, 20000),
        "gpus": gpus,
        "storage_total_gb": num("storage_total_gb", 1, 100000),
        "storage_free_gb": num("storage_free_gb", 0, 100000),
        "disk": {
            "name": text("name", 120, disk_in), "type": text("type", 16, disk_in),
            "size_gb": num("size_gb", 1, 100000, disk_in),
            "wear_percent": num("wear_percent", 0, 100, disk_in),
            "power_on_hours": num("power_on_hours", 0, 1000000, disk_in),
            "temp_c": num("temp_c", 0, 125, disk_in),
            "written_tb": num("written_tb", 0, 100000, disk_in),
            "errors": num("errors", 0, 1000000000, disk_in),
            "smart_ok": smart_ok, "smart_reason": text("smart_reason", 80, disk_in),
            "health_status": text("health_status", 40, disk_in),
        },
        "battery_charge_percent": num("charge_percent", 0, 100, bat),
        "battery_health_percent": num("health_percent", 0, 150, bat),
        "battery_cycles": num("cycles", 0, 100000, bat),
        "battery_status": text("status", 30, bat),
    }
    # Insights/recommendations from measured values only, bilingual.
    insights, recommendations = [], []
    def add(en, ar, rec_en=None, rec_ar=None):
        insights.append({"en": en, "ar": ar})
        if rec_en:
            recommendations.append({"en": rec_en, "ar": rec_ar})
    bh = clean["battery_health_percent"]
    if bh is not None and bh <= 70:
        add(f"Battery health {bh}% is at/below the 70% replacement threshold.",
            f"صحة البطارية {bh}% عند أو أقل من حد الاستبدال 70%.",
            "Replace the battery as soon as possible; keep a backup of important files.",
            "استبدل البطارية في أقرب وقت، واحتفظ بنسخة احتياطية من ملفاتك المهمة.")
    elif bh is not None and bh < 85:
        add(f"Battery health {bh}% shows noticeable wear.",
            f"صحة البطارية {bh}% تُظهر تآكلًا ملحوظًا.",
            "Limit charging to 80% if your laptop supports it and avoid high heat.",
            "حدّد الشحن عند 80% إن أمكن وتجنب الحرارة العالية.")
    if clean["storage_total_gb"] and clean["storage_free_gb"] is not None \
            and clean["storage_free_gb"] / clean["storage_total_gb"] < 0.1:
        add("Storage is over 90% full.", "التخزين ممتلئ بأكثر من 90%.",
            "Free up space or move large files; a nearly full SSD slows down and wears faster.",
            "حرّر مساحة أو انقل الملفات الكبيرة؛ امتلاء SSD يبطئه ويزيد تآكله.")
    if clean["ram_gb"] is not None and clean["ram_gb"] < 8:
        add(f"RAM is {clean['ram_gb']} GB, under 8 GB.", f"الرامات {clean['ram_gb']}GB، أقل من 8GB.",
            "Upgrading RAM (if the model allows) is usually the cheapest speed improvement.",
            "ترقية الرامات (إن سمح الموديل) عادة أرخص تحسين للسرعة.")
    wear = clean["disk"]["wear_percent"]
    if wear is not None and wear >= 80:
        add(f"Disk wear is {wear}% of rated life.", f"استهلاك القرص {wear}% من عمره المقدر.",
            "Back up now and plan a disk replacement.", "خذ نسخة احتياطية الآن وخطط لاستبدال القرص.")
    if clean["disk"]["smart_ok"] is False:
        add("SMART reports a disk problem (failure predicted).",
            "SMART يفيد بوجود مشكلة في القرص (فشل متوقع).",
            "Back up immediately and replace the disk.", "انسخ ملفاتك فورًا واستبدل القرص.")
    if clean["cpu_temp_c"] is not None and clean["cpu_temp_c"] >= 90:
        add(f"CPU temperature is {clean['cpu_temp_c']}°C, very high.",
            f"حرارة المعالج {clean['cpu_temp_c']}° مئوية، مرتفعة جدًا.",
            "Clean fans/vents and consider new thermal paste.",
            "نضّف المراوح والمداخل وفكّر في تغيير المعجون الحراري.")
    # Unavailable is derived from what was actually measured, never assumed.
    unavailable = []
    if not clean["cpu_model"]:
        unavailable.append("CPU model")
    if clean["cpu_temp_c"] is None:
        unavailable.append("CPU temperature")
    if not gpus:
        unavailable.append("GPU")
    if wear is None and clean["disk"]["smart_ok"] is None:
        unavailable.append("disk SMART/wear")
    if bh is None:
        unavailable.append("battery health")
    if clean["battery_charge_percent"] is None:
        unavailable.append("battery charge")
    reasons = rep.get("unavailable_reasons") if isinstance(rep.get("unavailable_reasons"), dict) else {}
    unavailable_reasons = {k: str(reasons[k])[:200] for k in unavailable
                           if isinstance(reasons.get(k), str)}
    measured = [k for k in ("cpu_model", "cpu_cores_logical", "cpu_cores_physical",
                            "cpu_temp_c", "ram_gb", "gpus", "storage_total_gb",
                            "storage_free_gb", "disk", "battery_health_percent")
                if clean.get(k) not in (None, [], {})]
    # Same health methodology as the frontend canonical report: Overall
    # Health only from battery health / disk wear / SMART. RAM capacity
    # and free space are capacity indicators; temperature is an operating
    # condition. Neither counts toward health.
    def _interp(points, x):
        if x <= points[0][0]:
            return points[0][1]
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            if x <= x1:
                return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
        return points[-1][1]
    _m = {}
    if bh is not None:
        _m["battery"] = (0.55, max(0.0, min(100.0, 100 - 60 * math.log(100 / max(bh, 1)) / math.log(100 / 70))))
    if clean["disk"]["smart_ok"] is False:
        _m["storage"] = (0.45, 10.0)
    elif wear is not None:
        _m["storage"] = (0.45, max(0.0, min(100.0, 100 - 60 * (wear / 90))))
    _capacity = {}
    if clean["ram_gb"] is not None:
        _capacity["ram"] = {"score": round(_interp([(2, 20), (4, 35), (8, 60), (12, 75), (16, 90), (32, 100)], clean["ram_gb"])),
                            "basis": "RAM capacity (capacity/performance, not health)"}
    if clean["storage_total_gb"] and clean["storage_free_gb"] is not None:
        _fp = 100 * clean["storage_free_gb"] / clean["storage_total_gb"]
        _capacity["storage_free"] = {"score": round(_interp([(0, 10), (5, 35), (10, 60), (15, 80), (25, 95), (50, 100)], _fp)),
                                     "free_pct": round(_fp, 1), "warning": _fp < 10,
                                     "basis": "free space (capacity warning, not disk health)"}
    _operating = {}
    if clean["cpu_temp_c"] is not None:
        _operating["cpu_temperature"] = {"temp_c": clean["cpu_temp_c"],
            "basis": "measured operating condition at scan time, not long-term health"}
    if len(_m) >= 2:
        _tw = sum(w for w, _ in _m.values())
        _score = round(sum(w * sc for w, sc in _m.values()) / _tw, 1)
        health = {"score": _score, "status": status(_score), "insufficient": False,
                  "measured_components": sorted(_m), "health_indicators": sorted(_m),
                  "capacity_indicators": _capacity, "operating_conditions": _operating,
                  "explanation": "Overall Health from measured hardware-health indicators only (battery health, disk wear, SMART); capacity and temperature excluded."}
    else:
        health = {"score": None, "status": "unavailable", "insufficient": True,
                  "measured_components": sorted(_m), "health_indicators": sorted(_m),
                  "capacity_indicators": _capacity, "operating_conditions": _operating,
                  "explanation": "Not enough measured hardware-health indicators (needs at least two of: battery health, disk wear, SMART); RAM capacity, free space and temperature do not count as health."}
    return {"ok": True, "stored": False, "report": clean, "insights": insights,
            "recommendations": recommendations, "unavailable": unavailable,
            "unavailable_reasons": unavailable_reasons, "measured": measured,
            "health": health}


MAX_UPLOAD_BYTES = 10 * 1024 * 1024

async def _read_upload(upload):
    data = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Uploaded file is too large (max 10 MB).")
    return data


@app.post("/api/analyze")
async def analyze(battery: Optional[UploadFile] = File(None), dxdiag: Optional[UploadFile] = File(None),
                  age_years: str = Form(""), hours: str = Form(""), habit: str = Form("normal"),
                  storage: str = Form(""), free: str = Form(""), tbw: str = Form(""),
                  written: str = Form(""), cycles: str = Form(""), dust: str = Form("normal"),
                  paste_age_years: str = Form(""), use_local: str = Form("")):
    bat, spec, extra = None, {}, []
    if battery and battery.filename:
        bat = parse_battery_report(decode(await _read_upload(battery)))
    if dxdiag and dxdiag.filename:
        spec = parse_dxdiag(decode(await _read_upload(dxdiag)))
    if use_local and not IS_CLOUD:
        lb, loc, extra = await run_in_threadpool(collectors.collect_all)
        for k, v in loc.items():
            if not spec.get(k):
                spec[k] = v
        if not (bat and bat.get("design")) and lb:
            bat = lb
    elif use_local:
        extra.append("قياسات الجهاز مش متاحة في النسخة السحابية؛ استُخدمت الملفات المرفوعة فقط.")
    p = {"age_years": fl(age_years), "hours": fl(hours), "habit": _habit(habit),
         "storage": storage if storage in ("nvme", "ssd", "hdd") else None,
         "free": fl(free) if fl(free) is not None else spec.get("free_pct"), "tbw": fl(tbw),
         "written": fl(written), "cycles": fl(cycles), "dust": _dust(dust), "paste_age_years": fl(paste_age_years)}
    res = analyze_core(bat, spec, p)
    res["notes"] += extra
    res["mode"] = "upload"
    return res


@app.post("/api/scan")
async def scan(age_years: str = Form(""), hours: str = Form(""), habit: str = Form("normal"),
               dust: str = Form("normal"), paste_age_years: str = Form(""), tbw: str = Form(""),
               written: str = Form(""), cycles: str = Form(""), free: str = Form(""), storage: str = Form("")):
    """One-click REAL scan of the machine running this server."""
    guard_local()
    bat, spec, notes = await run_in_threadpool(collectors.collect_all)
    dev = spec.get("device_id")
    _LAST_DEVICE_ID["id"] = dev
    prior = history.load(dev)
    bat = history.merge_battery_history(bat, prior)
    rate = history.disk_rate_tb_month(prior)
    if rate and spec.get("disk") is not None:
        spec["disk"]["rate_tb_month"] = rate
    dk = spec.get("disk") or {}
    p = {"age_years": fl(age_years), "hours": fl(hours), "habit": _habit(habit), "dust": _dust(dust),
         "storage": storage if storage in ("nvme", "ssd", "hdd") else dk.get("type"),
         "free": fl(free) if fl(free) is not None else spec.get("free_pct"),
         "tbw": fl(tbw), "written": fl(written), "cycles": fl(cycles), "paste_age_years": fl(paste_age_years),
         "battery_expected": False}   # collectors already explain a missing battery
    res = analyze_core(bat, spec, p)
    saved = history.record(dev, history.snapshot(bat, spec), prior)
    res["notes"] += [n for n in notes if n not in res["notes"]]
    res["mode"] = "scan"
    res["agent"] = agent_info(spec)
    res["device_info"] = build_device_info(spec, bat)
    res["history_info"] = history.summary(history.load(dev) if saved else prior, saved)
    return res


@app.post("/api/browser-scan")
async def browser_scan(request: Request):
    """Limited scan for visitors without the local agent: only what the browser itself can see."""
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "bad json")
    num = lambda k, lo, hi: (float(data[k]) if isinstance(data.get(k), (int, float)) and lo <= data[k] <= hi else None)
    cores, mem = num("cores", 1, 256), num("memory_gb", 0.25, 512)
    gpu = clean_gpu(str(data.get("gpu") or ""))
    spec = {"gpus": [gpu] if gpu else [], "vram_gb": 0, "os": str(data.get("platform") or "")[:60],
            "model": str(data.get("model") or "")[:60] or None, "os_kind": "browser"}
    if cores:
        spec["cores"] = int(cores)
    if mem:
        spec["ram_gb"] = mem
    if num("battery_percent", 0, 100) is not None:
        spec["live"] = {"battery_percent": num("battery_percent", 0, 100), "plugged": bool(data.get("plugged"))}
    p = {"age_years": fl(data.get("age_years")), "hours": fl(data.get("hours")), "habit": _habit(data.get("habit")),
         "dust": _dust(data.get("dust")), "storage": "ssd", "free": None, "battery_expected": False,
         "ram_estimated": True}   # browser RAM is capped/estimated, never measured
    res = analyze_core(None, spec, p)
    res["notes"] += ["ده فحص سريع من المتصفح: بيكشف فقط عدد الأنوية ونوع الكارت وجزء من حجم الرامات. "
                     "مفيش قراءة لسعة البطارية ولا القرص ولا المعالج، فالثقة منخفضة. للفحص الكامل شغّل الـ Agent المحلي."]
    if mem and mem >= 8:
        res["notes"].append("المتصفح بيعرض الرامات بحد أقصى 8GB، فالرقم ممكن يكون أقل من الحقيقي.")
    res["mode"] = "browser"
    # Preliminary browser scan of the VISITOR's device only (never the
    # server's hardware). Every value is labelled measured / estimated /
    # unavailable; CPU temperature, battery health and SMART can never be
    # read by a browser and are never invented.
    res["source_labels"] = {"cores": "measured", "gpu": "measured (browser-reported name)",
                            "ram_gb": "estimated (browser-capped at 8 GB)",
                            "battery": "charge measured, health unavailable",
                            "storage": "estimated browser quota, not disk size"}
    res["unavailable"] = ["battery health", "disk SMART/wear", "CPU model",
                          "CPU temperature", "real disk capacity"]
    res["visitor_os"] = str(data.get("visitor_os") or "")[:40] or None
    bat_pct = num("battery_percent", 0, 100)
    res["fields"] = [
        {"key": "visitor_os", "value": res["visitor_os"], "kind": "measured" if res["visitor_os"] else "unavailable"},
        {"key": "cores", "value": spec.get("cores"), "kind": "measured" if spec.get("cores") else "unavailable"},
        {"key": "ram_gb", "value": spec.get("ram_gb"), "kind": "estimated" if spec.get("ram_gb") else "unavailable",
         "note": "browser caps reported RAM at 8 GB"},
        {"key": "gpu", "value": gpu or None, "kind": "measured" if gpu else "unavailable"},
        {"key": "battery_charge_percent", "value": bat_pct,
         "kind": "measured" if bat_pct is not None else "unavailable"},
        {"key": "battery_health_percent", "value": None, "kind": "unavailable",
         "note": "browsers cannot read battery health"},
        {"key": "storage_quota_gb", "value": num("storage_quota_gb", 0, 100000),
         "kind": "estimated", "note": "browser storage quota, not real disk size"},
        {"key": "cpu_temperature", "value": None, "kind": "unavailable",
         "note": "browsers cannot read CPU temperature"},
        {"key": "disk_smart_wear", "value": None, "kind": "unavailable",
         "note": "browsers cannot read SMART/disk wear"},
    ]
    res["device_info"] = [{"k": k, "v": str(v), "src": "المتصفح"} for k, v in
                          (("الموديل", spec.get("model")), ("النظام", spec.get("os")), ("كارت الشاشة", gpu),
                           ("الأنوية (منطقية)", spec.get("cores")), ("الرامات (تقريبي)", spec.get("ram_gb")),
                           ("التخزين (حصة المتصفح، تقديري)", data.get("storage_quota_gb"))) if v]
    return res



# ───────────────────────── Security scanner API (local only) ─────────────────────────
async def _json(request: Request) -> dict:
    try:
        d = await request.json()
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


@app.post("/api/security/start")
async def sec_start(request: Request):
    guard_local()
    d = await _json(request)
    mode = d.get("mode") if d.get("mode") in ("quick", "full", "custom") else "quick"
    path = str(d.get("path") or "").strip().strip('"') or None
    if mode == "custom":
        if not path or not os.path.exists(path):
            raise HTTPException(400, "المسار مش موجود.")
        path = os.path.abspath(path)
    job = scanner.start(mode, path, BASE, {"defender_scan": bool(d.get("defender_scan")), "clamav": d.get("clamav", True)})
    if job is None:
        raise HTTPException(409, "في فحص شغّال حاليًا.")
    return scanner.public(job, False)


@app.get("/api/security/status")
def sec_status():
    guard_local()
    return scanner.public(scanner.JOB, False)


@app.get("/api/security/result")
def sec_result():
    guard_local()
    return scanner.public(scanner.JOB, True)


@app.post("/api/security/cancel")
def sec_cancel():
    guard_local()
    if scanner.JOB.get("state") == "running":
        scanner.JOB["cancel"] = True
    return scanner.public(scanner.JOB, False)


@app.post("/api/security/quarantine")
async def sec_quarantine(request: Request):
    guard_local()
    d = await _json(request)
    allowed = {os.path.abspath(f["path"]) for f in scanner.JOB.get("findings", [])
               if f.get("category") in ("file", "clamav") and f.get("path")}
    try:
        return scanner.quarantine(str(d.get("path") or ""), allowed)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/security/quarantine")
def sec_qlist():
    guard_local()
    return {"items": scanner.quarantine_list()}


@app.post("/api/security/restore")
async def sec_restore(request: Request):
    guard_local()
    d = await _json(request)
    try:
        return scanner.restore(str(d.get("id") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


def pick_port(start: int = 8000) -> int:
    for port in range(start, start + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return start


def main():
    import uvicorn
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    port = pick_port(int(os.environ.get("PORT", "8000")))
    url = f"http://127.0.0.1:{port}"
    print(f"\n  Laptop Longevity Master v{VERSION}\n  Open: {url}   (Ctrl+C to stop)")
    print(f"  Admin rights: {'yes' if collectors.is_admin() else 'no (SMART/Wear readings may be unavailable)'}\n")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.3, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
