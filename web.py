"""Shared helpers for modules that surface personal / business web pages (Google, Email, WhatsApp)."""
import re
from typing import Optional
from urllib.parse import urlparse

from app.platforms.base import Candidate, Context, Platform, contacts_from_text
from app.services.search_service import SearchResult
from app.utils.normalizers import clean_person_name

# Social domains are handled by their own modules; aggregators and media are never "a prospect".
BLOCKED_HOSTS = (
    "linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com", "threads.net", "threads.com", "youtube.com", "youtu.be",
    "wikipedia.org", "yelp.com", "tripadvisor.", "reddit.com", "quora.com", "pinterest.", "tiktok.com", "eventbrite.", "meetup.com",
    "glassdoor.", "indeed.", "crunchbase.com", "zoominfo.com", "rocketreach.co", "apollo.io", "clutch.co", "yellowpages.", "mapquest.com",
    "medium.com", "forbes.com", "wsj.com", "nytimes.com", "washingtonpost.com", "bbc.", "cnn.com", "espn.com", "amazon.", "ebay.",
    "google.com", "bing.com", "github.com", "substack.com", "wa.me", "whatsapp.com",
)
LISTICLE = re.compile(r"\b(top\s*\d+|best\s+\d*|\d+\s+best|list of|directory|near me|reviews?|jobs?|hiring|ranking|guide|how to|events?|tickets?|news|results?)\b", re.I)
ORG_WORDS = {"club", "fc", "team", "league", "association", "society", "news", "blog", "magazine", "network", "group", "community", "official", "department", "university", "school", "association", "foundation", "company", "agency", "studio", "solutions", "services", "restaurant", "cafe", "bar", "grill", "kitchen", "hotel", "inc", "llc", "ltd"}


def host_blocked(url: str) -> bool:
    h = urlparse(url).netloc.lower()
    return any(b in h for b in BLOCKED_HOSTS)


def looks_like_person(name: str) -> bool:
    toks = name.split()
    if not 2 <= len(toks) <= 4:
        return False
    if any(t.lower().strip(".") in ORG_WORDS for t in toks):
        return False
    return all(re.fullmatch(r"[A-Z][\w'.\u00c0-\u024f-]*", t) for t in toks)


def web_candidate(r: SearchResult, ctx: Context, name_from_title: bool = True) -> Optional[Candidate]:
    if host_blocked(r.link) or LISTICLE.search(r.title or ""):
        return None
    name = clean_person_name(r.title) if name_from_title else ""
    if not name:
        return None
    if ctx.intent.target_type == "individual" and not looks_like_person(name):
        return None
    c = Candidate(platform="Web", url=r.link, name=name, kind="web", snippet=r.snippet)
    contacts_from_text(c, f"{r.title} {r.snippet}", (ctx.gl or "").upper() or None)
    return c


class WebPlatform(Platform):
    def parse(self, r: SearchResult, ctx: Context) -> Optional[Candidate]:
        return web_candidate(r, ctx)
