"""Run: python -m pytest -q   (from the project folder)"""
import os, sys, json, plistlib, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from fastapi.testclient import TestClient

import app as A
import collectors as C
import history as H
import inference as I
from parsers import parse_battery_report, parse_dxdiag

TODAY = dt.date(2026, 12, 10)

EN_REPORT = """<html><body><h2>Installed batteries</h2><table>
<tr><td><span class="label">NAME</span></td><td>DELL 4GVMP31</td></tr>
<tr><td><span class="label">DESIGN CAPACITY</span></td><td>51,000 mWh</td></tr>
<tr><td><span class="label">FULL CHARGE CAPACITY</span></td><td>42,500 mWh</td></tr>
<tr><td><span class="label">CYCLE COUNT</span></td><td>310</td></tr></table>
<h2>Usage history</h2><table><thead><tr><th>PERIOD</th><th>BATTERY DURATION</th><th>AC DURATION</th></tr></thead>
<tr><td>2026-11-03 - 2026-11-10</td><td>10:00:00</td><td>40:00:00</td></tr>
<tr><td>2026-11-10 - 2026-11-17</td><td>12:30:00</td><td>37:30:00</td></tr>
<tr><td>2026-11-17 - 2026-11-24</td><td>-</td><td>50:00:00</td></tr>
<tr><td>2026-11-24 - 2026-12-01</td><td>20:00:00</td><td>30:00:00</td></tr></table>
<h2>Battery capacity history</h2><table>
<tr><td>2026-09-01 - 2026-09-08</td><td>44,000 mWh</td><td>51,000 mWh</td></tr>
<tr><td>2026-10-06 - 2026-10-13</td><td>43,300 mWh</td><td>51,000 mWh</td></tr>
<tr><td>2026-11-10 - 2026-11-17</td><td>42,600 mWh</td><td>51,000 mWh</td></tr></table></body></html>"""

AR_REPORT = """<html><body><table>
<tr><td>الاسم</td><td>BAT0</td></tr>
<tr><td>السعة التصميمية</td><td>٥١٬٠٠٠ mWh</td></tr>
<tr><td>سعة الشحن الكامل</td><td>٤٢٬٥٠٠ mWh</td></tr>
<tr><td>عدد الدورات</td><td>٣١٠</td></tr></table>
<table><tr><td>٢٠٢٦-١١-٠٣ - ٢٠٢٦-١١-١٠</td><td>٢:٠٠:٠٠</td><td>٥:٠٠:٠٠</td></tr></table></body></html>"""


# ───────────── parsers ─────────────
def test_battery_report_english():
    b = parse_battery_report(EN_REPORT)
    assert (b["design"], b["full"], b["cycles"]) == (51000, 42500, 310)
    assert b["history_n"] == 3 and b["history"][0]["date"] == "2026-09-01"
    # (50 + 50 + 50 + 50) h over 28 days = 7.14 h/day, measured from the report
    assert b["usage_hours_per_day"] == pytest.approx(7.14, abs=0.01)


def test_battery_report_localized_arabic_digits():
    b = parse_battery_report(AR_REPORT)
    assert (b["design"], b["full"], b["cycles"]) == (51000, 42500, 310)
    assert b["localized"] is True


def test_dxdiag_still_parses():
    t = "Processor: 11th Gen Intel(R) Core(TM) i5-1135G7 @ 2.40GHz (8 CPUs), ~2.4GHz\nMemory: 16384MB RAM\nCard name: Intel(R) Iris(R) Xe Graphics\nBIOS: Dell 1.2, 3/10/2022"
    s = parse_dxdiag(t)
    assert s["cores"] == 8 and s["ram_gb"] == 16.0 and s["bios_iso"] == "2022-03-10"


# ───────────── collectors ─────────────
NVME = {"device": {"type": "nvme"}, "model_name": "Samsung SSD 970 EVO 500GB", "user_capacity": {"bytes": 500107862016},
        "smart_status": {"passed": True}, "power_on_time": {"hours": 4300}, "temperature": {"current": 41},
        "nvme_smart_health_information_log": {"percentage_used": 7, "data_units_written": 61_000_000, "power_on_hours": 4300,
                                              "temperature": 41, "media_errors": 0, "available_spare": 100, "critical_warning": 0}}
SATA = {"device": {"type": "sat"}, "model_name": "CT500MX500SSD1", "rotation_rate": 0, "logical_block_size": 512,
        "smart_status": {"passed": False}, "power_on_time": {"hours": 9000}, "temperature": {"current": 38},
        "ata_smart_attributes": {"table": [
            {"id": 5, "name": "Reallocated_Sector_Ct", "value": 100, "raw": {"value": 3}},
            {"id": 202, "name": "Percent_Lifetime_Remain", "value": 82, "raw": {"value": 18}},
            {"id": 241, "name": "Total_LBAs_Written", "value": 100, "raw": {"value": 400_000_000_000}},
            {"id": 197, "name": "Current_Pending_Sector", "value": 100, "raw": {"value": 1}}]}}


def test_smartctl_nvme():
    d = C.parse_smartctl_json(NVME)
    assert d["type"] == "nvme" and d["wear"] == 7 and d["poh"] == 4300
    assert d["written_tb"] == pytest.approx(31.23, abs=0.01)      # 61M units * 512,000 B


def test_smartctl_sata_failing():
    d = C.parse_smartctl_json(SATA)
    assert d["wear"] == 18 and d["smart_predict"] is True and d["errors"] == 4
    assert d["written_tb"] == pytest.approx(204.8, abs=0.1)


def test_linux_battery_energy_and_charge(tmp_path):
    ps = tmp_path / "sys/class/power_supply"
    (ps / "BAT0").mkdir(parents=True)
    for k, v in {"type": "Battery", "energy_full": "42500000", "energy_full_design": "51000000", "cycle_count": "310",
                 "technology": "Li-poly", "status": "Discharging", "capacity": "64"}.items():
        (ps / "BAT0" / k).write_text(v)
    (ps / "hidpp_battery_0").mkdir()          # a mouse: must be ignored
    for k, v in {"type": "Battery", "scope": "Device", "energy_full": "1", "energy_full_design": "2"}.items():
        (ps / "hidpp_battery_0" / k).write_text(v)
    (ps / "BAT1").mkdir()                     # charge-based battery
    for k, v in {"type": "Battery", "charge_full": "3000000", "charge_full_design": "4000000", "voltage_min_design": "11400000", "cycle_count": "0"}.items():
        (ps / "BAT1" / k).write_text(v)
    bats = C.linux_batteries(str(tmp_path))
    assert len(bats) == 2
    b0 = next(b for b in bats if b["cycles"])
    assert (b0["design"], b0["full"], b0["cycles"]) == (51000, 42500, 310)
    b1 = next(b for b in bats if not b["cycles"])
    assert b1["design"] == pytest.approx(45600, abs=1) and b1["cycles"] is None


def test_linux_dmi(tmp_path):
    d = tmp_path / "sys/class/dmi/id"
    d.mkdir(parents=True)
    for k, v in {"sys_vendor": "LENOVO", "product_name": "20XW00", "product_version": "ThinkPad X1 Carbon Gen 9",
                 "bios_date": "03/10/2022", "chassis_type": "10"}.items():
        (d / k).write_text(v)
    out = C.linux_dmi(str(tmp_path))
    assert out["model"] == "LENOVO ThinkPad X1 Carbon Gen 9" and out["bios_iso"] == "2022-03-10" and out["is_portable"] is True


def test_macos_ioreg_apple_silicon():
    xml = plistlib.dumps([{"CycleCount": 212, "DesignCapacity": 6075, "AppleRawMaxCapacity": 5400, "MaxCapacity": 100, "Temperature": 3041}]).decode()
    b = C.parse_ioreg_battery(xml)
    assert (b["design"], b["full"], b["cycles"], b["unit"]) == (6075, 5400, 212, "mAh") and b["temp_c"] == 30.4


def test_windows_mapping():
    d = {"cpu": {"Name": "Intel(R) Core(TM) i7-11800H @ 2.30GHz", "NumberOfCores": 8, "NumberOfLogicalProcessors": 16, "MaxClockSpeed": 2304},
         "gpu": [{"Name": "NVIDIA GeForce RTX 3050 Ti Laptop GPU", "AdapterRAM": 4293918720}, {"Name": "Microsoft Remote Display Adapter"}],
         "gpumem": [{"Name": "NVIDIA GeForce RTX 3050 Ti Laptop GPU", "Mem": 4 * 2 ** 30}],
         "bios": "2022-03-10", "osinstall": "2023-01-05", "sys": {"Manufacturer": "ASUS", "Model": "TUF A15"}, "uuid": "AAAA-1",
         "chassis": [10], "ram": [{"Capacity": 8 * 2 ** 30, "ConfiguredClockSpeed": 3200, "SMBIOSMemoryType": 26}] * 2,
         "sysdisk": 1, "disks": [{"Id": "0", "Name": "USB stick", "Media": "SSD", "Bus": "USB", "Wear": None},
                                 {"Id": "1", "Name": "WDC PC SN730", "Media": "SSD", "Bus": "NVMe", "Size": 512110190592, "Wear": 4, "POH": 3100, "Temp": 40, "Err": 0}],
         "smart": [{"PredictFailure": False}], "drive": [{"Status": "OK"}], "thermal": [{"CurrentTemperature": 3231}]}
    s = C.windows_spec_from_ps(d, {})
    assert s["cores_physical"] == 8 and s["gpus"] == ["NVIDIA GeForce RTX 3050 Ti Laptop GPU"] and s["vram_gb"] == 4.0
    assert s["ram_gb"] == 16.0 and s["ram_type"] == "DDR4" and s["ram_speed"] == 3200 and s["is_portable"] is True
    assert s["disk"]["name"] == "WDC PC SN730" and s["disk"]["type"] == "nvme" and s["disk"]["wear"] == 4
    assert s["thermal_zone_c"] == pytest.approx(50.0, abs=0.1)


# ───────────── inference ─────────────
def test_age_window_and_hours():
    age, src, notes = I.estimate_age({"cpu": "Intel(R) Core(TM) i7-8550U", "bios_iso": "2025-05-01"}, None, TODAY)
    assert src == "cpu" and age > 6 and notes                 # BIOS updated after purchase -> corrected
    age, src, _ = I.estimate_age({"cpu": "Intel(R) Core(TM) i7-12700H", "bios_iso": "2022-08-01"}, None, TODAY)
    assert src == "bios" and 4.2 < age < 4.5
    assert I.estimate_age({}, 5.0, TODAY)[:2] == (5.0, "user")
    assert I.estimate_hours(None, {"usage_hours_per_day": 7.1}, {}, 3)[1] == "report"
    assert I.estimate_hours(None, None, {"disk": {"poh": 6000}}, 3)[1] == "smart"
    assert I.estimate_hours(None, None, {}, 3) == (6.0, "assumed")


# ───────────── engine ─────────────
def _scan_like():
    bat = parse_battery_report(EN_REPORT)
    spec = {"cpu": "Intel(R) Core(TM) i7-11800H @ 2.30GHz", "cores": 16, "cores_physical": 8, "ram_gb": 16.0, "gpus": ["NVIDIA GeForce RTX 3050 Ti"],
            "vram_gb": 4, "model": "ASUS TUF A15", "bios_iso": "2022-03-10", "os_kind": "windows", "free_pct": 41.0,
            "disk": {"type": "nvme", "name": "WDC PC SN730", "wear": 7, "written_tb": 31.2, "poh": 4300, "temp": 41, "smart_predict": False}}
    return bat, spec


def test_engine_uses_measured_values():
    bat, spec = _scan_like()
    r = A.analyze_core(bat, spec, {"habit": "normal", "dust": "normal", "storage": "nvme", "free": 41.0})
    ev = {e["k"]: e for e in r["evidence"]}
    assert r["hours_source"] == "report" and r["hours_per_day"] == pytest.approx(7.1, abs=0.1)
    assert ev["عمر الكتابة للقرص (TBW)"]["real"] is True and "~446 TB" in ev["عمر الكتابة للقرص (TBW)"]["v"]     # 31.2 / 0.07
    assert ev["إجمالي الكتابة على القرص"]["src"] == "smartctl"
    assert ev["عمر الجهاز"]["real"] is True and r["age_source_label"] == "تاريخ الـ BIOS"
    assert r["measured_pct"] > 55 and 0 < r["score"] <= 100
    assert any(e["src"] for e in r["evidence"])


def test_engine_marks_assumptions_honestly():
    r = A.analyze_core(None, {}, {"battery_expected": False})
    ev = {e["k"]: e for e in r["evidence"]}
    assert ev["عمر الجهاز"]["real"] is False and "(افتراض)" in ev["عمر الجهاز"]["v"]
    assert ev["ساعات التشغيل يوميًا"]["real"] is False
    assert r["confidence"] <= 60 and not any("بيانات بطارية" in n for n in r["notes"])


def test_two_machines_give_different_results():
    bat, spec = _scan_like()
    a = A.analyze_core(bat, spec, {"storage": "nvme", "free": 41.0})
    spec2 = dict(spec, cpu="Intel(R) Core(TM) i5-8250U", cores=8, cores_physical=4, ram_gb=8.0, bios_iso="2018-06-01",
                 disk={"type": "hdd", "name": "ST1000LM035"})
    b = A.analyze_core(dict(bat, full=30000), spec2, {"storage": "hdd", "free": 12.0})
    assert a["score"] != b["score"] and a["remaining_months"] != b["remaining_months"]


# ───────────── history ─────────────
def test_history_real_trends(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_DATA_DIR", str(tmp_path))
    dev = "abc123"
    now = dt.datetime.now()
    rows = [(now - dt.timedelta(days=d), full, wr) for d, full, wr in ((60, 49000, 10.0), (30, 47500, 16.0), (0, 46000, 22.0))]
    os.makedirs(H.data_dir(), exist_ok=True)
    with open(H._file(), "w", encoding="utf-8") as f:
        for t, full, wr in rows:
            f.write(json.dumps({"id": dev, "t": t.replace(microsecond=0).isoformat(), "bat_full": full, "bat_design": 51000, "written_tb": wr}) + "\n")
    snaps = H.load(dev)
    assert len(snaps) == 3 and H.disk_rate_tb_month(snaps) == pytest.approx(6.0, abs=0.2)     # 12 TB / 2 months
    merged = H.merge_battery_history({"design": 51000, "full": 46000, "history": []}, snaps)
    assert merged["history_n"] == 3
    fit = A.fit_battery_history(merged)
    assert fit and fit[0] == pytest.approx(-2.94, abs=0.2)                                  # 3000 of 51000 mWh lost in 2 months
    assert H.record(dev, {"t": now.isoformat(), "bat_full": 46000}, snaps) is False           # too soon after the last one
    assert H.clear(dev) == 3 and H.load(dev) == []


def test_history_trend_is_compact_and_preserves_missing_values():
    points = H.trend([{"t": "2026-12-10T12:00:00", "bat_full": 42500, "bat_design": 51000,
                       "wear": 7, "written_tb": 31.2},
                      {"t": "2026-12-11T12:00:00", "free_pct": 42.0}], limit=10)
    assert points[0]["battery_pct"] == pytest.approx(83.3, abs=0.1)
    assert points[0]["wear_pct"] == 7 and points[0]["written_tb"] == 31.2
    assert points[1]["battery_pct"] is None and points[1]["free_pct"] == 42.0


# ───────────── API ─────────────
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_DATA_DIR", str(tmp_path))
    return TestClient(A.app, base_url="http://127.0.0.1:8000")


def test_health_and_real_scan_on_this_machine(client):
    h = client.get("/api/health").json()
    assert h["mode"] == "local"
    r = client.post("/api/scan", data={})
    assert r.status_code == 200
    j = r.json()
    assert j["mode"] == "scan" and j["agent"]["os"] in ("windows", "linux", "macos")
    assert any(row["k"] == "المعالج" for row in j["device_info"])                       # CPU really read from this machine
    cpu_ev = next(e for e in j["evidence"] if e["k"] == "المعالج")
    assert cpu_ev["real"] is True


def test_local_guard_blocks_foreign_host_and_origin(client):
    assert TestClient(A.app, base_url="http://evil.example.com").get("/api/health").status_code == 403
    assert client.get("/api/health", headers={"Origin": "https://evil.example.com"}).status_code == 403
    assert client.get("/api/health", headers={"Origin": "http://127.0.0.1:5500"}).status_code == 200


def test_cloud_mode_never_reads_the_server(monkeypatch):
    monkeypatch.setattr(A, "IS_CLOUD", True)
    c = TestClient(A.app)
    assert c.get("/api/health").json()["mode"] == "cloud"
    assert c.post("/api/scan", data={}).status_code == 403
    assert c.get("/api/local").status_code == 403
    r = c.post("/api/browser-scan", json={"cores": 12, "memory_gb": 8, "platform": "Windows",
                                          "gpu": "ANGLE (NVIDIA, NVIDIA GeForce RTX 3050 Ti Laptop GPU (0x000025A0) Direct3D11 vs_5_0 ps_5_0, D3D11)"})
    j = r.json()
    assert r.status_code == 200 and j["mode"] == "browser" and "RTX 3050" in j["cards"][1]["value"] and j["confidence"] <= 60


def test_upload_flow_and_download(client):
    files = {"battery": ("battery-report.html", EN_REPORT.encode(), "text/html")}
    j = client.post("/api/analyze", files=files, data={"storage": "ssd"}).json()
    assert j["mode"] == "upload" and j["hours_source"] == "report"
    z = client.get("/download/agent.zip")
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"


def test_history_trend_endpoint(client, monkeypatch):
    monkeypatch.setattr(A, "_LAST_DEVICE_ID", {"id": "device-test"})
    assert client.get("/api/history/trend").status_code == 200


def test_demo_is_flagged(client):
    assert client.get("/api/demo-analysis").json().get("demo") is True
