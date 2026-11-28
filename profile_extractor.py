"""Fetches public web pages (robots.txt respected, SSRF-guarded) and pulls contact details and cross-links from them.

Social profile pages are never fetched: they sit behind login walls and scraping them is not permitted.
"""
import asyncio
import json
import logging
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from app.platforms import REGISTRY
from app.platforms.base import Candidate, contacts_from_text
from app.utils.normalizers import norm_url
from app.utils.validators import is_public_http_url, is_valid_email

log = logging.getLogger("extractor")
UA = "ProspectDiscoveryBot/1.0 (+public-pages-only; respects robots.txt)"
MAX_BYTES = 800_000
SOCIAL = [p for p in REGISTRY if hasattr(p, "canonical")]


class ProfileExtractor:
    def __init__(self, client: httpx.AsyncClient, timeout: float, max_pages: int):
        self.client, self.timeout, self.max_pages = client, timeout, max_pages
        self._robots: dict[str, RobotFileParser | None] = {}

    async def _allowed(self, url: str) -> bool:
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self._robots:
            rp = RobotFileParser()
            try:
                r = await self.client.get(origin + "/robots.txt", headers={"User-Agent": UA}, timeout=self.timeout, follow_redirects=True)
                rp.parse(r.text.splitlines()) if r.status_code == 200 else rp.parse([])
                self._robots[origin] = rp
            except Exception:
                self._robots[origin] = None  # unreachable robots.txt: treat as allowed
        rp = self._robots[origin]
        return True if rp is None else rp.can_fetch(UA, url)

    async def _fetch(self, url: str) -> str | None:
        if not is_public_http_url(url) or not await self._allowed(url):
            return None
        try:
            r = await self.client.get(url, headers={"User-Agent": UA, "Accept": "text/html"}, timeout=self.timeout, follow_redirects=True)
            if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
                return None
            if not is_public_http_url(str(r.url)):  # redirect landed somewhere internal
                return None
            return r.text[:MAX_BYTES]
        except Exception as e:
            log.info("fetch failed %s: %s", url, e)
            return None

    def parse_html(self, c: Candidate, html: str, base: str, region: str | None) -> None:
        soup = BeautifulSoup(html, "html.parser")
        ld_blocks = [t.string or "" for t in soup.find_all("script", type="application/ld+json")]
        for t in soup(["script", "style", "noscript"]):
            t.decompose()
        # JSON-LD Person / Organization is the most reliable self-published identity data
        for raw in ld_blocks:
            try:
                data = json.loads(raw)
            except Exception:
                continue
            for node in (data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []):
                if not isinstance(node, dict) or node.get("@type") not in ("Person", "Organization", "LocalBusiness"):
                    continue
                if node.get("email") and is_valid_email(str(node["email"]).replace("mailto:", "")):
                    e = str(node["email"]).replace("mailto:", "").lower()
                    if e not in c.emails:
                        c.emails.append(e)
                addr = node.get("address")
                if isinstance(addr, dict):
                    c.location_hint = c.location_hint or ", ".join(str(addr.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry") if addr.get(k))
                for sa in node.get("sameAs", []) if isinstance(node.get("sameAs"), list) else []:
                    self._add_outbound(c, sa)
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if href.lower().startswith("mailto:"):
                contacts_from_text(c, href[7:].split("?")[0], region)
            elif href.lower().startswith("tel:"):
                contacts_from_text(c, href[4:], region)
            else:
                full = urljoin(base, href)
                contacts_from_text(c, full if "wa.me" in full or "whatsapp.com" in full else "", region)
                self._add_outbound(c, full)
        text = " ".join(soup.get_text(" ", strip=True).split())
        c.page_text = text[:4000]
        contacts_from_text(c, text[:20000], region)

    @staticmethod
    def _add_outbound(c: Candidate, url: str) -> None:
        for p in SOCIAL:
            got = p.canonical(url)
            if got:
                c.outbound[norm_url(got[0])] = p.label
                return

    async def enrich(self, cands: list[Candidate], region: str | None) -> int:
        web = [c for c in cands if c.kind == "web"][: self.max_pages]

        async def one(c: Candidate):
            html = await self._fetch(c.url)
            if html:
                self.parse_html(c, html, c.url, region)

        await asyncio.gather(*(one(c) for c in web), return_exceptions=True)
        return len(web)
