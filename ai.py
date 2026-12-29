"""Short AI news notes with Google Gemini (free tier key: AI_API_KEY secret).

What the AI does: reads the NEW filtered headlines of one bot (at most
AI_MAX_HEADLINES_PER_CALL) and writes a short plain-English note:
what happened, is it good or bad for this symbol, and how big a deal it is.
The note is text only. It NEVER changes a buy or sell decision.

Cost control (also enforced by the runner):
  * only called when there are new headlines,
  * at most once per bot per candle,
  * cap on headlines per call,
  * every call returns its token count so the runner can log it.

If AI_API_KEY is missing, ai_enabled() is False: no call is made, raw
headlines are shown, and the runner logs "AI off".
This module never raises: every problem comes back as {"ok": False, ...}.
"""

import json
import os
import urllib.error
import urllib.request

from config import AI_MAX_HEADLINES_PER_CALL, AI_MODEL, AI_TIMEOUT_SECONDS

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"

PROMPT = (
    "You are a careful news desk for a PAPER trading bot. Read these recent headlines about {name} ({symbol}).\n"
    "Write a short plain-English note for the owner (at most 80 words, 3 bullets):\n"
    "1) What happened.\n2) Good or bad for {symbol}, or mixed.\n3) How big a deal (small / normal / big), with the reason.\n"
    "Only use the headlines. If the headlines are weak or one-sided, say so. No price predictions, no advice.\n\n"
    "Headlines:\n{headlines}"
)


def ai_key():
    key = os.environ.get("AI_API_KEY", "").strip()
    return key or None


def ai_enabled():
    return ai_key() is not None


def build_prompt(name, symbols, headlines):
    lines = []
    for h in headlines[:AI_MAX_HEADLINES_PER_CALL]:
        src = h.get("source") or ""
        lines.append(f"- {h['title']}" + (f" ({src})" if src else ""))
    return PROMPT.format(name=name, symbol="/".join(symbols), headlines="\n".join(lines))


def parse_gemini_response(data):
    """Pull the note text and token count out of a Gemini JSON response."""
    text, tokens = "", 0
    try:
        cands = data.get("candidates") or []
        parts = cands[0]["content"]["parts"] if cands else []
        text = " ".join(str(p.get("text", "")).strip() for p in parts).strip()
        usage = data.get("usageMetadata") or {}
        tokens = int(usage.get("totalTokenCount") or 0)
    except Exception:  # noqa: BLE001
        pass
    return text, tokens


class GeminiAI:
    """Small client: one call = one short note. Never raises."""

    def __init__(self, key=None, model=AI_MODEL, opener=urllib.request.urlopen, timeout=AI_TIMEOUT_SECONDS):
        self.key = key if key is not None else ai_key()
        self.model = model
        self.opener = opener
        self.timeout = timeout

    def note(self, name, symbols, headlines):
        """Return {ok, note, tokens, error, model}. Never raises."""
        result = {"ok": False, "note": "", "tokens": 0, "error": "", "model": self.model}
        if not self.key:
            result["error"] = "AI off: AI_API_KEY is not set."
            return result
        if not headlines:
            result["error"] = "no new headlines"
            return result
        body = json.dumps({"contents": [{"parts": [{"text": build_prompt(name, symbols, headlines)}]}],
                           "generationConfig": {"temperature": 0.2, "maxOutputTokens": 220}}).encode("utf-8")
        url = GEMINI_URL.format(model=self.model, key=self.key)
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with self.opener(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text, tokens = parse_gemini_response(data)
            result["tokens"] = tokens
            if not text:
                result["error"] = "empty AI answer"
                return result
            result["ok"] = True
            result["note"] = text
            return result
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:200]
            except Exception:  # noqa: BLE001
                pass
            result["error"] = f"HTTP {exc.code}: {detail}".strip()
            return result
        except Exception as exc:  # noqa: BLE001 - AI must never fail a tick
            result["error"] = f"{type(exc).__name__}: {exc}"
            return result
