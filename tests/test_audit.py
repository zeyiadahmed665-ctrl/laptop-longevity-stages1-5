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
