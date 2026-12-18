"""Byte AI Assistant backend.

Byte answers laptop questions using Google Gemini. The API key stays
on the backend, read from the GEMINI_API_KEY environment variable.
It is never sent to the frontend, responses, or logs.

Privacy contract: a local scan report is forwarded to Gemini only when
the request carries explicit include_scan_consent=true, and even then the
context is reduced server-side to an allowlist of technical fields. The
frontend applies the same allowlist before sending; this is defense in
depth so identifiers cannot reach Gemini through a modified client.
"""
import json
import os
import urllib.error
import urllib.request

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()

SYSTEM_PROMPT = """You are Byte, the Laptop Longevity assistant.
You only help with laptop topics: hardware and upgrades (RAM, SSD, CPU, GPU,
battery compatibility), laptop buying guidance, maintenance, troubleshooting,
explaining real scan results, performance/health recommendations, and comparing
laptop models or specifications.
Politely decline unrelated questions and redirect to laptop topics.
Never invent hardware measurements, compatibility, specifications, prices, or
store availability. If real scan context is provided, use only those values and
clearly distinguish measured values from estimates. If information is
insufficient, say so. Keep answers clear and practical. Be friendly, warm, and conversational, like a
helpful friend who knows laptops. Match length to the question: simple question,
short answer; technical question, organized explanation with markdown headings,
bold key points, bullet or numbered steps, and tables for comparisons. Use an
emoji occasionally where it genuinely helps, never in every sentence. When real
scan context is provided and the user asks about their device, present a short
diagnostic: what is healthy, what needs attention, simple explanation, and a
practical fix right after each problem, ending with an encouraging line. Use
callout lines starting with ✅ for healthy, ⚠️ for warnings, and 🔴 for critical
issues. Never claim you scanned the device; the context comes from the app's scan. Always reply in the same language the user wrote in: Arabic for Arabic, English for English. Do not translate hardware names, model numbers, or technical terms.
For RAM or other upgrade purchases: if the laptop model is unknown, ask for
it first. Determine supported generation (DDR4/DDR5), maximum capacity, and
frequency only from verified device information or the provided scan context;
never invent compatibility or recommend a specific module without sufficient
information. Ask about desired capacity when needed, and explain compatibility
before any purchase recommendation.
You do not have access to the user's location, maps, or routing. Never invent
coordinates, addresses, routes, distances, or ETAs. For location or directions
questions, explain this limitation clearly and redirect to laptop topics."""


_SCAN_SCALAR_FIELDS = (
    "mode", "visitor_os", "os", "os_release", "arch", "model", "cpu_model",
    "cpu_cores_logical", "cpu_cores_physical", "cpu_temp_c", "ram_gb",
    "ram_modules", "ram_type", "ram_speed_mhz", "storage_total_gb",
    "storage_free_gb", "score", "status", "measured_pct",
)
_SCAN_NESTED_FIELDS = {
    "visitor": ("visitor_os", "cores", "memory_gb", "gpu",
                "storage_quota_gb", "storage_used_gb", "battery_percent",
                "plugged"),
    "disk": ("name", "type", "size_gb", "wear_percent", "power_on_hours",
             "temp_c", "written_tb", "errors", "smart_ok", "health_status"),
    "battery": ("charge_percent", "health_percent", "cycles", "status",
                "plugged"),
}
_SCAN_LIST_FIELDS = {
    "fields": ("key", "value", "kind", "note"),
    "cards": ("key", "value", "score", "status", "health_percent"),
    "gpus": ("name", "vram_gb", "temp_c"),
}
_SCAN_LABEL_FIELDS = (
    "cores", "ram_gb", "gpu", "battery_charge_percent",
    "battery_health_percent", "storage_quota_gb", "cpu_temperature",
    "disk_smart_wear",
)


def _primitive(value):
    if isinstance(value, str):
        return value[:300]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return value
    return None


def _pick(source, fields):
    if not isinstance(source, dict):
        return {}
    out = {}
    for field in fields:
        if field in source:
            value = _primitive(source[field])
            if value is not None or source[field] is None:
                out[field] = value
    return out


def sanitize_scan_context(context):
    """Reduce consented scan context to required technical fields only."""
    if not isinstance(context, dict):
        return None
    report = context.get("report") if isinstance(context.get("report"), dict) else context
    clean = _pick(report, _SCAN_SCALAR_FIELDS)
    for field, allowed in _SCAN_NESTED_FIELDS.items():
        nested = _pick(report.get(field), allowed)
        if nested:
            clean[field] = nested
    for field, allowed in _SCAN_LIST_FIELDS.items():
        if isinstance(report.get(field), list):
            clean[field] = [
                item for item in (
                    _pick(entry, allowed) for entry in report[field][:24]
                ) if item
            ]
    if isinstance(report.get("unavailable"), list):
        clean["unavailable"] = [
            item[:120] for item in report["unavailable"][:24]
            if isinstance(item, str)
        ]
    labels = _pick(report.get("source_labels"), _SCAN_LABEL_FIELDS)
    if labels:
        clean["source_labels"] = labels
    health = _pick(report.get("health"),
                   ("score", "status", "insufficient", "explanation"))
    if isinstance(report.get("health"), dict) and isinstance(
            report["health"].get("measured_components"), list):
        health["measured_components"] = [
            str(x)[:30] for x in report["health"]["measured_components"][:8]]
    if health:
        clean["health"] = health
    if isinstance(report.get("components"), dict):
        comps = {}
        for key in ("cpu", "ram", "storage", "battery", "gpu"):
            picked = _pick(report["components"].get(key),
                           ("value", "score", "kind", "category", "basis",
                            "health_percent", "wear_percent", "temp_c"))
            if picked:
                comps[key] = picked
        if comps:
            clean["components"] = comps
    for field in ("insights", "recommendations"):
        if isinstance(report.get(field), list):
            clean[field] = [x[:300] for x in report[field][:12]
                            if isinstance(x, str)]
    kind = context.get("kind")
    return {
        "source": "latest local scan explicitly attached by the user",
        "kind": kind if kind in ("browser", "full-scanner", "local-agent")
                else "local-scan",
        "report": clean,
    }


def _gemini_reply(message: str, context: dict | None, history: list | None = None) -> str:
    """Call Gemini and return its text. Raises HTTPException on failure."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            503,
            "Byte is not configured yet: set the GEMINI_API_KEY environment "
            "variable on the backend, then restart the server.",
        )

    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    prompt = message
    if history:
        turns = "\n".join(
            f"{t.get('from', 'user')}: {t.get('text', '')}"
            for t in history[-8:] if isinstance(t, dict) and t.get("text")
        )
        if turns:
            prompt = f"Conversation so far:\n{turns}\n\nUser question: {message}"
    if context:
        prompt += (
            "\n\nReal scan/analysis context from this laptop (source of truth, "
            f"do not invent beyond it):\n{json.dumps(context, ensure_ascii=False)}"
        )

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    body = json.dumps({
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"parts": [{"text": prompt}]}],
    }).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Never echo the key or upstream body. 400/401/403 usually mean a
        # bad/revoked key or wrong model; 429 is quota. Scanning/reports
        # keep working regardless.
        if exc.code == 404:
            raise HTTPException(
                502,
                "Byte's configured AI model is not supported by the AI "
                "service. The site owner should set GEMINI_MODEL to a "
                "currently supported model. Scanning and reports still work.",
            )
        if exc.code in (400, 401, 403):
            raise HTTPException(
                502,
                "Byte's AI key was rejected by the AI service. The site "
                "owner should check GEMINI_API_KEY (and GEMINI_MODEL) in "
                "the backend environment. Scanning and reports still work.",
            )
        if exc.code == 429:
            raise HTTPException(
                502,
                "Byte's AI quota is exhausted right now. Scanning and "
                "reports still work; try Byte again later.",
            )
        raise HTTPException(
            502,
            "Byte's AI service returned an error. Scanning and reports "
            "still work offline.",
        )
    except (urllib.error.URLError, TimeoutError, OSError):
        raise HTTPException(
            502,
            "Byte could not reach the AI service. Byte requires an internet "
            "connection; scanning and reports still work offline.",
        )
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(502, "Byte received an invalid response. Please try again.")

    try:
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise HTTPException(502, "Byte received an invalid response. Please try again.")


@router.post("/api/byte/chat")
async def byte_chat(request: Request):
    """Chat with Byte.

    Body: {"message": str, "history": [...], "context": {...} optional,
    "include_scan_consent": bool}. Scan context is accepted only with
    explicit consent and is sanitized before it can reach Gemini.
    """
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid request body.")
    if not isinstance(data, dict):
        raise HTTPException(400, "Invalid request body.")
    message = str(data.get("message") or "").strip()
    if not message:
        raise HTTPException(400, "Message must not be empty.")
    if len(message) > 4000:
        raise HTTPException(413, "Message is too long (max 4000 characters).")
    context = data.get("context") if isinstance(data.get("context"), dict) else None
    if context is not None and len(json.dumps(context)) > 20000:
        raise HTTPException(413, "Scan context is too large; please retry with a fresh scan.")
    if context is not None:
        if data.get("include_scan_consent") is not True:
            raise HTTPException(
                400,
                "Scan context requires explicit consent to include the "
                "latest scan with this Byte message.",
            )
        context = sanitize_scan_context(context)
    history = data.get("history") if isinstance(data.get("history"), list) else None
    if history is not None:
        history = [t for t in history if isinstance(t, dict) and isinstance(t.get("text"), str)][-8:]
        history = [{"from": str(t.get("from") or "user")[:20], "text": t["text"][:2000]} for t in history]
    return {"reply": _gemini_reply(message, context, history)}
