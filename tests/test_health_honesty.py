"""Phase 2: no unsupported health claims; measured-only scoring."""
import app as A


def _all_text(r):
    parts = [x["name"] + x["why"] for x in r["risks"]]
    parts += [a["title"] + a["detail"] for a in r["actions"]]
    parts += [e["k"] + e["v"] for e in r["evidence"]]
    parts += [c["note"] for c in r["cards"]]
    return " ".join(parts)


def test_no_unsupported_claims_without_measurements():
    r = A.analyze_core(None, {}, {"battery_expected": False})
    text = _all_text(r)
    for banned in ("المعجون الحراري (استبدال)", "المراوح (صيانة", "السيليكون",
                   "استهلاك 90% عمر", "عمر المعجون", "عمر المراوح"):
        assert banned not in text
    assert r["score"] is None and r["health"]["insufficient"] is True
    assert r["risks"] == []


def test_measured_battery_and_wear_score_with_basis():
    bat = {"full": 983, "design": 4059, "cycles": 500}
    spec = {"cpu": "Intel i5", "cores": 8, "ram_gb": 8, "free_pct": 40,
            "disk": {"type": "ssd", "wear": 7, "written_tb": 31}}
    r = A.analyze_core(bat, spec, {"free": 40})
    assert r["health"]["insufficient"] is False
    assert set(r["health"]["measured_components"]) == {"battery", "storage"}
    assert "ram" in r["health"]["capacity_indicators"]
    assert 0 < r["score"] < 70
    assert any("24.2" in b["basis"] for b in r["health"]["basis"])
    assert any("بطارية" in x["name"] for x in r["risks"])
    assert "المعجون" not in _all_text(r)


def test_paste_advice_only_on_measured_high_temp():
    spec = {"cpu": "Intel i5", "cores": 8, "ram_gb": 16, "free_pct": 50,
            "thermal_zone_c": 95, "disk": {"type": "ssd", "wear": 5}}
    r = A.analyze_core(None, spec, {"free": 50})
    assert any(a["id"] == "paste" for a in r["actions"])
    assert any("حرارة" in x["name"] for x in r["risks"])
    spec["thermal_zone_c"] = 55
    r2 = A.analyze_core(None, spec, {"free": 50})
    assert not any(a["id"] in ("paste", "fan") for a in r2["actions"])


def test_ram_and_free_space_alone_cannot_create_health_score():
    spec = {"cpu": "Intel i5", "cores": 8, "ram_gb": 32, "free_pct": 80,
            "thermal_zone_c": 50, "disk": {"type": "ssd"}}
    r = A.analyze_core(None, spec, {"free": 80})
    assert r["score"] is None and r["health"]["insufficient"] is True
    assert r["health"]["health_indicators"] == []
    assert r["health"]["capacity_indicators"]["ram"]["score"] > 0
    assert "cpu_temperature" in r["health"]["operating_conditions"]


def test_one_health_indicator_alone_is_insufficient():
    bat = {"full": 3000, "design": 4000, "cycles": 100}
    spec = {"cpu": "Intel i5", "cores": 8, "ram_gb": 16, "free_pct": 50,
            "disk": {"type": "ssd"}}
    r = A.analyze_core(bat, spec, {"free": 50})
    assert r["score"] is None
    assert r["health"]["health_indicators"] == ["battery"]
