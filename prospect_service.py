"""Orchestrates the full pipeline: understand -> discover -> enrich -> consolidate -> score -> respond."""
import asyncio
import logging
import time
from collections import Counter

import httpx

from app.config import Settings
from app.platforms import REGISTRY
from app.platforms.base import Candidate, Context
from app.schemas import Prospect, ProspectResponse, SocialLink
from app.services.deduplication_service import Cluster, consolidate
from app.services.profile_extractor import ProfileExtractor
from app.services.query_service import QueryService, is_plausible_query
from app.services.relevance_service import RelevanceService, Scored
from app.services.search_service import SearchError, SearchService
from app.utils.cache import TTLCache
from app.utils.normalizers import norm_url

log = logging.getLogger("pipeline")

OUTPUT_ORDER = ["Facebook", "Instagram", "LinkedIn", "X", "YouTube", "Threads", "Google", "Email", "WhatsApp", "Phone"]


class InvalidQuery(Exception):
    pass


class NoSearchProvider(Exception):
    pass


class AllPlatformsFailed(Exception):
    def __init__(self, status: dict):
        super().__init__("every platform failed")
        self.status = status


class ProspectService:
    def __init__(self, settings: Settings, client: httpx.AsyncClient, query: QueryService, search: SearchService,
                 extractor: ProfileExtractor, relevance: RelevanceService, cache: TTLCache):
        self.s, self.client, self.query, self.search = settings, client, query, search
        self.extractor, self.relevance, self.cache = extractor, relevance, cache

    async def _run_platform(self, p, ctx: Context):
        try:
            cands = await asyncio.wait_for(p.discover(ctx), timeout=self.s.platform_timeout)
            return p.name, cands, {"status": "ok", "candidates": len(cands)}
        except asyncio.TimeoutError:
            return p.name, [], {"status": "failed", "reason": "timeout"}
        except SearchError as e:
            return p.name, [], {"status": "failed", "reason": str(e)[:160]}
        except Exception as e:  # one module must never take the request down
            log.exception("platform %s crashed", p.name)
            return p.name, [], {"status": "failed", "reason": f"{type(e).__name__}: {str(e)[:120]}"}

    async def discover(self, raw_query: str, debug: bool = False) -> dict:
        t0 = time.time()
        if not is_plausible_query(raw_query):
            raise InvalidQuery("Query must be a meaningful natural-language search, e.g. 'Football lovers in Washington DC in USA'.")
        if not self.search.available:
            raise NoSearchProvider("No search provider configured. Set SERPER_API_KEY (or BRAVE_API_KEY).")

        ckey = "resp:" + norm_url("https://q/" + raw_query.lower().replace(" ", "-"))
        if (hit := self.cache.get(ckey)) is not None and not debug:
            return hit

        intent = await self.query.understand(raw_query)
        ctx = Context(intent=intent, search=self.search, num=self.s.max_results_per_platform,
                      youtube_key=self.s.youtube_api_key, client=self.client, timeout=self.s.request_timeout)
        results = await asyncio.gather(*(self._run_platform(p, ctx) for p in REGISTRY))
        status = {name: st for name, _, st in results}
        if all(st["status"] == "failed" for st in status.values()):
            raise AllPlatformsFailed(status)

        cands: list[Candidate] = [c for _, cs, _ in results for c in cs]
        fetched = await self.extractor.enrich(cands, (ctx.gl or "").upper() or None)
        clusters = consolidate(cands, intent.location_terms)
        scored = await self.relevance.filter(clusters, intent)
        prospects = [p for p in (self._to_prospect(s) for s in scored) if p]

        body = ProspectResponse(query=raw_query, total_prospects=len(prospects), prospects=prospects).model_dump()
        self.cache.set(ckey, body)
        if debug:
            body = dict(body)
            body["debug"] = {
                "intent": intent.model_dump(), "platform_status": status, "pages_fetched": fetched,
                "candidates": len(cands), "clusters": len(clusters), "search_calls": self.search.calls,
                "llm_calls": self.query.llm.calls, "elapsed_seconds": round(time.time() - t0, 2),
                "scores": [{"name": s.cluster.members[0].name, "score": s.score, "reasons": s.reasons,
                            "sources": sorted({u for m in s.cluster.members for u in m.via})} for s in scored],
            }
        return body

    @staticmethod
    def _best_name(cl: Cluster) -> str:
        pri = {"LinkedIn": 0, "Facebook": 1, "Web": 2}
        ms = sorted(cl.members, key=lambda m: pri.get(m.platform, 3))
        counts = Counter(m.name for m in cl.members)
        top = counts.most_common(1)[0]
        return top[0] if top[1] > 1 else ms[0].name

    def _to_prospect(self, s: Scored) -> Prospect | None:
        links: dict[str, list[str]] = {}

        def add(platform: str, link: str):
            lst = links.setdefault(platform, [])
            if link not in lst and len(lst) < 2:
                lst.append(link)

        for m in s.cluster.members:
            if m.kind == "profile":
                add(m.platform, m.url)
            elif "Google" in m.via:
                add("Google", m.url)
            for e in m.emails:
                add("Email", f"mailto:{e}")
            for w in m.whatsapp:
                add("WhatsApp", w)
            for ph in m.phones:
                add("Phone", f"tel:{ph}")
        if not links:
            return None
        social = [SocialLink(platform=p, link=l) for p in OUTPUT_ORDER for l in links.get(p, [])]
        return Prospect(name=self._best_name(s.cluster), location=s.location_label, social_link=social)
