"""Synthetic fixtures. These are TEST DATA ONLY (reserved .example domains, invented people).
The running API never contains canned data; it only returns what real search providers return."""
import dataclasses
import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services.llm_service import LLMService  # noqa: E402
from app.services.profile_extractor import ProfileExtractor  # noqa: E402
from app.services.prospect_service import ProspectService  # noqa: E402
from app.services.query_service import QueryService  # noqa: E402
from app.services.relevance_service import RelevanceService  # noqa: E402
from app.services.search_service import SearchError, SearchResult, SearchService  # noqa: E402
from app.utils.cache import TTLCache  # noqa: E402


def make_settings(**kw) -> Settings:
    base = dict(serper_api_key="k", brave_api_key="", youtube_api_key="", llm_provider="none", llm_model="",
                anthropic_api_key="", gemini_api_key="", openai_api_key="", request_timeout=5, platform_timeout=10,
                max_results_per_platform=10, max_pages_to_fetch=8, cache_ttl=60, min_relevance=0.45)
    base.update(kw)
    return Settings(**base)


R = SearchResult
DB = {
    "linkedin.com/in": [
        R("Jordan Rivers - Football Coach - DC Youth Football | LinkedIn", "https://www.linkedin.com/in/jordan-rivers-dc",
          "Washington, District of Columbia, United States. Football coach and youth league organiser in Washington DC."),
        R("Pat Kim - Software Engineer | LinkedIn", "https://www.linkedin.com/in/pat-kim-sea", "Seattle, Washington. Software engineer, cloud infrastructure."),
        R("Someone - Post | LinkedIn", "https://www.linkedin.com/posts/someone_football-activity-123", "A post about football"),
    ],
    "instagram.com": [
        R("Jordan Rivers (@jordanrivers_dc) • Instagram photos and videos", "https://www.instagram.com/jordanrivers_dc/", "2,100 Followers. Football fan. Washington DC. Commanders season ticket holder."),
        R("Pat Kim (@patkim.dc) • Instagram photos and videos", "https://www.instagram.com/patkim.dc/", "Football lover from DC. Weekend pickup games in Washington DC."),
        R("Football in DC (post)", "https://www.instagram.com/p/ABC123/", "photo post"),
    ],
    "site:x.com": [
        R("Jordan Rivers (@jrivers_dc) / X", "https://x.com/jrivers_dc", "Football, coaching, Washington DC. Views my own."),
        R("Tweet", "https://x.com/jrivers_dc/status/1", "a tweet about football"),
    ],
    "facebook.com": [
        R("Casey Lee | Facebook", "https://www.facebook.com/casey.lee.dc", "Casey Lee. Football lover, Washington DC. Organises Sunday football games."),
        R("DC Football Group", "https://www.facebook.com/groups/dcfootball", "A group"),
    ],
    "threads": [
        R("Taylor Brooks (@tbrooks) • Threads, Say more", "https://www.threads.com/@tbrooks", "Baking and gardening in Washington DC."),
    ],
    "site:youtube.com": [
        R("Jordan Rivers - YouTube", "https://www.youtube.com/@jordanrivers", "Football coaching drills from Washington DC."),
    ],
    "about OR bio": [
        R("Jordan Rivers | Football Coach, Washington DC", "https://jordanrivers.example/", "Football coaching and youth development in Washington DC."),
        R("Top 10 Football Clubs in Washington DC", "https://listicle.example/top10", "list"),
        R("Wikipedia", "https://en.wikipedia.org/wiki/Football", "x"),
    ],
    "personal website": [],
    "wa.me": [
        R("Jordan Rivers | Football Coach, Washington DC", "https://jordanrivers.example/", "Chat on WhatsApp: https://wa.me/12025550143"),
    ],
    "@gmail.com": [
        R("Jordan Rivers | Contact", "https://jordanrivers.example/contact", "Football coaching Washington DC. Email jordan.rivers.dc@gmail.com"),
    ],
}

PAGE = """<html><head><script type="application/ld+json">{"@type":"Person","name":"Jordan Rivers","address":{"addressLocality":"Washington","addressRegion":"DC"},
"sameAs":["https://x.com/jrivers_dc","https://www.linkedin.com/in/jordan-rivers-dc"]}</script></head><body>
<h1>Jordan Rivers</h1><p>Football coach in Washington DC.</p>
<a href="mailto:jordan.rivers.dc@gmail.com">Email</a> <a href="tel:+1 202 555 0143">Call</a>
<a href="https://wa.me/12025550143">WhatsApp</a> <a href="https://www.instagram.com/jordanrivers_dc/">IG</a>
<script>var x="fake@trap.com"</script></body></html>"""


class FakeProvider:
    name = "fake"

    def __init__(self, fail_on: tuple = (), all_fail=False):
        self.fail_on, self.all_fail, self.queries = fail_on, all_fail, []

    async def search(self, query, num, gl):
        self.queries.append(query)
        if self.all_fail or any(f in query for f in self.fail_on):
            raise SearchError("simulated outage")
        out = []
        for key, items in DB.items():
            if key in query:
                out += items
        return out


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/robots.txt":
        return httpx.Response(404)
    if request.url.host == "jordanrivers.example":
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})
    return httpx.Response(404)


def build(provider: FakeProvider, **skw):
    s = make_settings(**skw)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cache = TTLCache(60)
    llm = LLMService(s, client)
    search = SearchService([provider] if provider else [], cache)
    return ProspectService(s, client, QueryService(llm, cache), search, ProfileExtractor(client, 5, 8), RelevanceService(llm, s.min_relevance), cache)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr("app.services.profile_extractor.is_public_http_url", lambda u: True)

    def _make(provider=None, **kw):
        app.state.service = build(provider, **kw)
        return TestClient(app)

    yield _make
    app.state.service = None
