"""Backend defense-in-depth for Byte scan-context consent."""
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app as appmod
import byte as byte_mod

client = TestClient(appmod.app, base_url="http://127.0.0.1")

CONTEXT = {
    "source": "latest local scan explicitly attached by the user",
    "kind": "full-scanner",
    "report": {
        "os": "Linux",
        "cpu_model": "Intel i5-1135G7",
        "ram_gb": 7.5,
        "hostname": "ziad-laptop",
        "username": "ziad",
        "serial": "SECRET-SERIAL",
        "deviceProfileId": "profile-secret",
        "battery": {"health_percent": 24.2, "serial": "BAT-SECRET"},
        "disk": {"wear_percent": 20, "serial": "DISK-SECRET"},
        "future_personal_field": "must stay local",
    },
}


def test_byte_context_without_consent_is_rejected_before_gemini(monkeypatch):
    calls = []
    monkeypatch.setattr(
        byte_mod, "_gemini_reply",
        lambda *args: calls.append(args) or "should not happen",
    )
    for consent in (None, False, "true", 1):
        payload = {"message": "explain", "context": CONTEXT}
        if consent is not None:
            payload["include_scan_consent"] = consent
        response = client.post("/api/byte/chat", json=payload)
        assert response.status_code == 400
    assert calls == []


def test_byte_message_without_context_needs_no_scan_consent(monkeypatch):
    seen = {}

    def fake(message, context, history=None):
        seen.update(message=message, context=context, history=history)
        return "ok"

    monkeypatch.setattr(byte_mod, "_gemini_reply", fake)
    response = client.post(
        "/api/byte/chat",
        json={"message": "hello", "include_scan_consent": False, "context": None},
    )
    assert response.status_code == 200
    assert seen["context"] is None


def test_byte_consented_context_is_sanitized_before_gemini(monkeypatch):
    seen = {}

    def fake(message, context, history=None):
        seen["context"] = context
        return "ok"

    monkeypatch.setattr(byte_mod, "_gemini_reply", fake)
    response = client.post(
        "/api/byte/chat",
        json={
            "message": "explain my scan",
            "include_scan_consent": True,
            "context": CONTEXT,
        },
    )
    assert response.status_code == 200
    context = seen["context"]
    assert context["kind"] == "full-scanner"
    assert context["report"]["cpu_model"] == "Intel i5-1135G7"
    assert context["report"]["battery"] == {"health_percent": 24.2}
    serialized = str(context)
    for secret in (
        "SECRET", "ziad-laptop", "profile-secret", "future_personal_field",
        "hostname", "username", "serial",
    ):
        assert secret not in serialized


def test_byte_gemini_failure_is_single_attempt_no_fallback(monkeypatch):
    calls = []

    def fail(message, context, history=None):
        calls.append((message, context))
        raise HTTPException(502, "Byte could not reach the AI service.")

    monkeypatch.setattr(byte_mod, "_gemini_reply", fail)
    response = client.post(
        "/api/byte/chat",
        json={
            "message": "explain my scan",
            "include_scan_consent": True,
            "context": CONTEXT,
        },
    )
    assert response.status_code == 502
    assert len(calls) == 1
