from fastapi.testclient import TestClient
import app as appmod
c=TestClient(appmod.app, base_url="http://127.0.0.1")
def test_health(): assert c.get("/api/health").status_code==200
def test_byte_empty(): assert c.post("/api/byte/chat",json={"message":""}).status_code==400
def test_byte_long(): assert c.post("/api/byte/chat",json={"message":"x"*4001}).status_code==413
def test_byte_bad_body(): assert c.post("/api/byte/chat",json=[1]).status_code==400
def test_report_bad_json():
    r=c.post("/api/report",content=b"not json",headers={"Content-Type":"application/json"})
    assert r.status_code==400
def test_assets_traversal():
    assert c.get("/assets/../app.py").status_code in (404,400)
def test_index(): assert c.get("/").status_code==200

def test_report_from_demo_analysis():
    demo = c.get("/api/demo-analysis").json()
    r = c.post("/api/report", json={"lang": "en", "analysis": demo})
    assert r.status_code == 400  # demo analysis has no model: clean 400, not 500
    r = c.post("/api/report.zip", json=demo)
    assert r.status_code == 400

def test_byte_oversized_history_is_capped(monkeypatch):
    import byte as byte_mod
    seen = {}
    def fake(message, context, history=None):
        seen["history"] = history
        return "ok"
    monkeypatch.setattr(byte_mod, "_gemini_reply", fake)
    big = [{"from": "user", "text": "x" * 5000} for _ in range(100)]
    r = c.post("/api/byte/chat", json={"message": "hi", "history": big})
    assert r.status_code == 200
    assert len(seen["history"]) <= 8
    assert all(len(t["text"]) <= 2000 for t in seen["history"])

def test_byte_oversized_context_rejected():
    r = c.post("/api/byte/chat", json={"message": "hi", "context": {"x": "y" * 21000}})
    assert r.status_code == 413

def test_report_malformed_analysis_no_500():
    bad = {"cards": [], "risks": "nope", "evidence": [], "curve": {}, "model": {}}
    r = c.post("/api/report", json={"lang": "en", "analysis": bad})
    assert r.status_code == 400
