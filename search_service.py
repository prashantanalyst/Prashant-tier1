"""Authorized web-search providers (Serper = Google results, Brave) with retry, rate limiting and caching."""
import asyncio
import hashlib
import logging
from dataclasses import dataclass
from typing import Optional, Protocol

import httpx

from app.config import Settings
from app.utils.cache import TTLCache

log = logging.getLogger("search")


@dataclass
class SearchResult:
    title: str
    link: str
    snippet: str


class SearchError(Exception):
    pass


class SearchProvider(Protocol):
    name: str

    async def search(self, query: str, num: int, gl: Optional[str]) -> list[SearchResult]: ...


async def _with_retry(fn, attempts: int = 3):
    last: Exception | None = None
    for i in range(attempts):
        try:
            r = await fn()
            if r.status_code in (429, 500, 502, 503):
                wait = min(float(r.headers.get("retry-after", 0.7 * 2**i)), 5.0)
                last = SearchError(f"HTTP {r.status_code}")
                await asyncio.sleep(wait)
                continue
            if r.status_code in (401, 403):
                raise SearchError(f"auth rejected (HTTP {r.status_code}); check API key / quota")
            r.raise_for_status()
            return r
        except (httpx.TimeoutException, httpx.TransportError) as e:
            last = e
            await asyncio.sleep(0.5 * (i + 1))
    raise SearchError(f"search failed after retries: {last}")


class SerperProvider:
    name = "serper"

    def __init__(self, key: str, client: httpx.AsyncClient, timeout: float):
        self.key, self.client, self.timeout = key, client, timeout

    async def search(self, query: str, num: int = 10, gl: Optional[str] = None) -> list[SearchResult]:
        body = {"q": query, "num": num}
        if gl:
            body["gl"] = gl
        r = await _with_retry(lambda: self.client.post(
            "https://google.serper.dev/search", headers={"X-API-KEY": self.key, "Content-Type": "application/json"},
            json=body, timeout=self.timeout))
        return [SearchResult(o.get("title", ""), o.get("link", ""), o.get("snippet", "")) for o in r.json().get("organic", []) if o.get("link")]


class BraveProvider:
    name = "brave"

    def __init__(self, key: str, client: httpx.AsyncClient, timeout: float):
        self.key, self.client, self.timeout = key, client, timeout

    async def search(self, query: str, num: int = 10, gl: Optional[str] = None) -> list[SearchResult]:
        params = {"q": query, "count": min(num, 20)}
        if gl:
            params["country"] = gl.upper()
        r = await _with_retry(lambda: self.client.get(
            "https://api.search.brave.com/res/v1/web/search", headers={"X-Subscription-Token": self.key, "Accept": "application/json"},
            params=params, timeout=self.timeout))
        return [SearchResult(o.get("title", ""), o.get("url", ""), o.get("description", "")) for o in r.json().get("web", {}).get("results", []) if o.get("url")]


class SearchService:
    """Tries providers in order, caches results, caps concurrency."""

    def __init__(self, providers: list[SearchProvider], cache: TTLCache, concurrency: int = 4):
        self.providers, self.cache = providers, cache
        self.sem = asyncio.Semaphore(concurrency)
        self.calls = 0

    @property
    def available(self) -> bool:
        return bool(self.providers)

    async def search(self, query: str, num: int = 10, gl: Optional[str] = None) -> list[SearchResult]:
        if not self.providers:
            raise SearchError("no search provider configured (set SERPER_API_KEY or BRAVE_API_KEY)")
        key = "s:" + hashlib.sha1(f"{query}|{num}|{gl}".encode()).hexdigest()
        if (hit := self.cache.get(key)) is not None:
            return hit
        errors = []
        for p in self.providers:
            try:
                async with self.sem:
                    self.calls += 1
                    res = await p.search(query, num, gl)
                self.cache.set(key, res)
                return res
            except SearchError as e:
                errors.append(f"{p.name}: {e}")
        raise SearchError("; ".join(errors))


def build_search_service(settings: Settings, client: httpx.AsyncClient, cache: TTLCache) -> SearchService:
    providers: list[SearchProvider] = []
    if settings.serper_api_key:
        providers.append(SerperProvider(settings.serper_api_key, client, settings.request_timeout))
    if settings.brave_api_key:
        providers.append(BraveProvider(settings.brave_api_key, client, settings.request_timeout))
    return SearchService(providers, cache)
