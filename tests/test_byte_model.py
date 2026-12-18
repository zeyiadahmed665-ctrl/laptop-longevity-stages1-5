"""Byte model configuration + Gemini error paths (mocked, no real key)."""
import io
import json
import urllib.error

import pytest
from fastapi import HTTPException

import byte as byte_mod


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _ok_payload(text="hello"):
    return json.dumps(
        {"candidates": [{"content": {"parts": [{"text": text}]}}]}
    ).encode()


def test_missing_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(HTTPException) as e:
        byte_mod._gemini_reply("hi", None)
    assert e.value.status_code == 503


def test_default_model_is_supported_and_env_configurable(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    seen = {}

    def fake_urlopen(request, timeout=30):
        seen["url"] = request.full_url
        return _Resp(_ok_payload("ok"))

    monkeypatch.setattr(byte_mod.urllib.request, "urlopen", fake_urlopen)
    assert byte_mod._gemini_reply("hi", None) == "ok"
    assert "gemini-3.5-flash-lite:generateContent" in seen["url"]
    assert "gemini-2.0-flash" not in seen["url"]

    monkeypatch.setenv("GEMINI_MODEL", "custom-model-x")
    assert byte_mod._gemini_reply("hi", None) == "ok"
    assert "custom-model-x:generateContent" in seen["url"]


@pytest.mark.parametrize("code,needle", [
    (403, "key was rejected"),
    (401, "key was rejected"),
    (404, "model is not supported"),
    (429, "quota"),
    (500, "returned an error"),
])
def test_gemini_http_errors(monkeypatch, code, needle):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")

    def fake_urlopen(request, timeout=30):
        raise urllib.error.HTTPError(request.full_url, code, "err", {}, None)

    monkeypatch.setattr(byte_mod.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(HTTPException) as e:
        byte_mod._gemini_reply("hi", None)
    assert e.value.status_code == 502
    assert needle in e.value.detail
    assert "test-key-not-real" not in e.value.detail


def test_gemini_network_error(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")

    def fake_urlopen(request, timeout=30):
        raise urllib.error.URLError("no route")

    monkeypatch.setattr(byte_mod.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(HTTPException) as e:
        byte_mod._gemini_reply("hi", None)
    assert e.value.status_code == 502
    assert "could not reach" in e.value.detail
