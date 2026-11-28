"""Provider-agnostic JSON LLM client (Anthropic, Gemini, OpenAI) over plain httpx.

Returns None on any failure so callers can fall back to deterministic logic.
"""
import asyncio
import json
import logging
import re
from typing import Optional

import httpx

from app.config import Settings

log = logging.getLogger("llm")

DEFAULT_MODELS = {
    "anthropic": "claude-haiku-5-5",
    "gemini": "gemini-3.5-flash-lite",
    "openai": "gpt-6-luna",
}


def _extract_json(text: str):
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"[\[{].*[\]}]", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
    return None


class LLMService:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.s = settings
        self.client = client
        self.provider = settings.llm_provider
        self.model = settings.llm_model or DEFAULT_MODELS.get(self.provider, "")
        self.calls = 0

    @property
    def enabled(self) -> bool:
        key = {"anthropic": self.s.anthropic_api_key, "gemini": self.s.gemini_api_key, "openai": self.s.openai_api_key}.get(self.provider, "")
        return bool(key)

    async def complete_json(self, system: str, user: str, max_tokens: int = 600) -> Optional[dict | list]:
        if not self.enabled:
            return None
        for attempt in range(3):
            try:
                self.calls += 1
                text = await self._call(system, user, max_tokens)
                data = _extract_json(text)
                if data is not None:
                    return data
                log.warning("LLM returned non-JSON, attempt %s", attempt + 1)
            except httpx.HTTPStatusError as e:
                code = e.response.status_code
                if code in (429, 500, 502, 503, 529):
                    await asyncio.sleep(min(0.6 * 2**attempt, 4))
                    continue
                log.warning("LLM HTTP %s: %s", code, e.response.text[:200])
                return None
            except (httpx.TimeoutException, httpx.TransportError) as e:
                log.warning("LLM transport error: %s", e)
                await asyncio.sleep(0.4 * (attempt + 1))
        return None

    async def _call(self, system: str, user: str, max_tokens: int) -> str:
        t = self.s.request_timeout + 8
        if self.provider == "anthropic":
            r = await self.client.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": self.s.anthropic_api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": self.model, "max_tokens": max_tokens, "temperature": 0, "system": system,
                      "messages": [{"role": "user", "content": user}]},
                timeout=t,
            )
            r.raise_for_status()
            return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        if self.provider == "gemini":
            r = await self.client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                headers={"x-goog-api-key": self.s.gemini_api_key},
                json={"systemInstruction": {"parts": [{"text": system}]},
                      "contents": [{"role": "user", "parts": [{"text": user}]}],
                      "generationConfig": {"temperature": 0, "maxOutputTokens": max_tokens, "responseMimeType": "application/json"}},
                timeout=t,
            )
            r.raise_for_status()
            parts = r.json()["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
        if self.provider == "openai":
            r = await self.client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.s.openai_api_key}"},
                json={"model": self.model, "max_completion_tokens": max_tokens,
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                timeout=t,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        raise RuntimeError(f"unknown provider {self.provider}")
