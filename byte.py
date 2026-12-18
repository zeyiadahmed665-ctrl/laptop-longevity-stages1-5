"""Byte AI Assistant backend.

Byte answers laptop questions using Google Gemini. The API key stays
on the backend, read from the GEMINI_API_KEY environment variable.
It is never sent to the frontend, responses, or logs.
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


def _gemini_reply(message: str, context: dict | None, history: list | None = None) -> str:
    """Call Gemini and return its text. Raises HTTPException on failure."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            503,
            "Byte is not configured yet: set the GEMINI_API_KEY environment "
            "variable on the backend, then restart the server.",
        )

    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash").strip()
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
    """Chat with Byte. Body: {"message": str, "context": {...} optional}"""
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
    history = data.get("history") if isinstance(data.get("history"), list) else None
    if history is not None:
        history = [t for t in history if isinstance(t, dict) and isinstance(t.get("text"), str)][-8:]
        history = [{"from": str(t.get("from") or "user")[:20], "text": t["text"][:2000]} for t in history]
    return {"reply": _gemini_reply(message, context, history)}
