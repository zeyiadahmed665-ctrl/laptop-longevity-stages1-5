"""history.py - local scan history (JSON lines) that turns repeated scans into REAL trends.

Each scan appends one snapshot (battery capacity, SSD wear, host writes, power-on hours).
After >= 30 days the battery decay slope is fitted from measured points, and after
>= 14 days the SSD write rate is measured instead of estimated.

Stored only on this computer: ~/.laptop-longevity/history.jsonl (override: LLM_DATA_DIR).
The device id is a salted hash of the hardware UUID, never the UUID itself.
"""
import os, sys
import json
import datetime as dt
from typing import List, Optional

MIN_GAP_HOURS = 6        # do not store several snapshots within a few hours


def data_dir() -> str:
    if os.environ.get("LLM_DATA_DIR"):
        return os.environ["LLM_DATA_DIR"]
    # Portable: data beside the app (USB or local copy), never forced to home.
    base = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    portable = os.path.join(base, "data-portable")
    try:
        os.makedirs(portable, exist_ok=True)
        probe = os.path.join(portable, ".write-test")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return portable
    except OSError:
        return os.path.join(os.path.expanduser("~"), ".laptop-longevity")


def _file() -> str:
    return os.path.join(data_dir(), "history.jsonl")


def load(device_id: Optional[str]) -> List[dict]:
    if not device_id:
        return []
    out = []
    try:
        with open(_file(), "r", encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("id") == device_id:
                    out.append(r)
    except OSError:
        return []
    out.sort(key=lambda r: r.get("t", ""))
    return out


def snapshot(bat: Optional[dict], spec: dict) -> dict:
    dk = spec.get("disk") or {}
    s = {"t": dt.datetime.now().replace(microsecond=0).isoformat(),
         "free_pct": spec.get("free_pct"),
         "wear": dk.get("wear"), "written_tb": dk.get("written_tb"), "poh": dk.get("poh")}
    if bat and bat.get("design") and bat.get("full"):
        s.update({"bat_full": bat["full"], "bat_design": bat["design"], "cycles": bat.get("cycles")})
    return {k: v for k, v in s.items() if v is not None}


def record(device_id: Optional[str], snap: dict, prior: Optional[List[dict]] = None) -> bool:
    """Append a snapshot unless one was saved very recently. Returns True when written."""
    if not device_id or len(snap) <= 1:
        return False
    prior = load(device_id) if prior is None else prior
    if prior:
        try:
            last = dt.datetime.fromisoformat(prior[-1]["t"])
            if (dt.datetime.now() - last).total_seconds() < MIN_GAP_HOURS * 3600:
                return False
        except (KeyError, ValueError):
            pass
    try:
        os.makedirs(data_dir(), exist_ok=True)
        with open(_file(), "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": device_id, **snap}, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False


def clear(device_id: Optional[str] = None) -> int:
    """Delete this device's snapshots (or everything when device_id is None). Returns rows removed."""
    try:
        with open(_file(), "r", encoding="utf-8") as f:
            rows = [l for l in f if l.strip()]
    except OSError:
        return 0
    keep = []
    for l in rows:
        try:
            if device_id is not None and json.loads(l).get("id") != device_id:
                keep.append(l)
        except ValueError:
            pass
    try:
        with open(_file(), "w", encoding="utf-8") as f:
            f.writelines(keep)
    except OSError:
        return 0
    return len(rows) - len(keep)


def battery_points(snaps: List[dict]) -> List[dict]:
    """One point per day (latest wins) in the same shape as the battery-report history."""
    by_day = {}
    for s in snaps:
        if s.get("bat_full") and s.get("bat_design"):
            by_day[s["t"][:10]] = {"date": s["t"][:10], "full": s["bat_full"], "design": s["bat_design"]}
    return [by_day[k] for k in sorted(by_day)]


def merge_battery_history(bat: Optional[dict], snaps: List[dict]) -> Optional[dict]:
    """Add locally-measured points to the report's own history (deduplicated by date)."""
    if not bat or not bat.get("design"):
        return bat
    pts = {p["date"]: p for p in battery_points(snaps) if p.get("design") and abs(p["design"] - bat["design"]) < 1}
    for p in bat.get("history") or []:
        pts[p["date"]] = p          # the OS report wins for days it covers
    merged = [pts[k] for k in sorted(pts)]
    bat = dict(bat)
    bat["history"], bat["history_n"] = merged, len(merged)
    return bat


def disk_rate_tb_month(snaps: List[dict]) -> Optional[float]:
    """Measured host-write rate (TB/month) from first vs last snapshot, needs >= 14 days."""
    pts = [(dt.datetime.fromisoformat(s["t"]), s["written_tb"]) for s in snaps if s.get("written_tb") is not None]
    if len(pts) < 2:
        return None
    (t0, w0), (t1, w1) = pts[0], pts[-1]
    days = (t1 - t0).total_seconds() / 86400
    if days < 14 or w1 < w0:
        return None
    return round((w1 - w0) / (days / 30.44), 3)


def summary(snaps: List[dict], wrote_now: bool) -> dict:
    return {"n": len(snaps), "first": snaps[0]["t"][:10] if snaps else None,
            "last": snaps[-1]["t"][:10] if snaps else None,
            "battery_points": len(battery_points(snaps)),
            "disk_rate_tb_month": disk_rate_tb_month(snaps), "saved_now": wrote_now}


def trend(snaps: List[dict], limit: int = 60) -> List[dict]:
    """Return a compact, JSON-safe time series for the history dashboard."""
    out = []
    for s in snaps[-max(1, int(limit)):]:
        design, full = s.get("bat_design"), s.get("bat_full")
        health = round(full / design * 100, 1) if design and full else None
        out.append({"date": str(s.get("t", ""))[:10],
                    "battery_pct": health,
                    "wear_pct": s.get("wear"),
                    "written_tb": s.get("written_tb"),
                    "free_pct": s.get("free_pct")})
    return out
