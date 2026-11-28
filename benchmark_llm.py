"""Measures real latency and JSON validity for the query-understanding task on the models you have keys for.
Usage: python scripts/benchmark_llm.py       (set the API keys in your environment first)
Accuracy here = exact match of city/country on a small labelled set. Extend GOLD for a stronger result.
"""
import asyncio
import statistics
import time

import httpx

from app.config import load_settings
from app.services.llm_service import DEFAULT_MODELS, LLMService
from app.services.query_service import SYSTEM

GOLD = [
    ("Football lovers in Washington DC in USA", "Washington DC", "USA"),
    ("Digital marketing agency owners in New York USA", "New York", "USA"),
    ("Startup founders in London UK", "London", "UK"),
    ("Cricket lovers in Ahmedabad India", "Ahmedabad", "India"),
    ("Restaurant owners in Dubai UAE", "Dubai", "UAE"),
]


async def main():
    s = load_settings()
    async with httpx.AsyncClient() as client:
        for provider in ("anthropic", "gemini", "openai"):
            keys = {"anthropic": s.anthropic_api_key, "gemini": s.gemini_api_key, "openai": s.openai_api_key}
            if not keys[provider]:
                print(f"{provider}: skipped (no key)")
                continue
            svc = LLMService(s, client)
            svc.provider, svc.model = provider, DEFAULT_MODELS[provider]
            times, ok, correct = [], 0, 0
            for q, city, country in GOLD * 2:
                t = time.time()
                d = await svc.complete_json(SYSTEM, q, 350)
                times.append(time.time() - t)
                if isinstance(d, dict):
                    ok += 1
                    loc = d.get("location") or {}
                    c1, c2 = str(loc.get("city", "")).lower(), str(loc.get("country", "")).lower()
                    correct += city.lower() in c1 and country.lower()[:2] in c2
            n = len(GOLD) * 2
            print(f"{provider}/{svc.model}: median {statistics.median(times):.2f}s, p95 {sorted(times)[int(n*0.95)-1]:.2f}s, valid JSON {ok}/{n}, location correct {correct}/{n}")


asyncio.run(main())
