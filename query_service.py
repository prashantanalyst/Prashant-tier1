"""Natural-language query understanding: LLM first, deterministic fallback second."""
import hashlib
import re

from app.schemas import Location, QueryIntent
from app.services.llm_service import LLMService
from app.utils.cache import TTLCache
from app.utils.normalizers import COUNTRY_CANON

SYSTEM = """You extract search parameters from a prospect discovery query. Reply with ONE JSON object only:
{"interest": str, "audience": str,
 "location": {"city": str|null, "state": str|null, "country": str|null},
 "target_type": "individual"|"business",
 "keywords": [3-6 short lowercase terms/synonyms for the interest],
 "role_terms": [lowercase role words if the audience is a profession, e.g. owner, founder, else []],
 "location_terms": [lowercase aliases of the city/area, e.g. "dc","washington","d.c."]}
Rules: use null when unknown, never invent a location. state must be the full state/region name when you are certain.
target_type is "business" only when the query asks for companies/venues, not for people who own or run them."""

AUDIENCE_SUFFIX = r"(lovers?|fans?|enthusiasts?|players?|followers?|owners?|founders?|co-?founders?|managers?|directors?|coaches|coach|influencers?|creators?|bloggers?|professionals?|experts?|photographers?|chefs?)"
ROLE_MAP = {
    "owner": ["owner", "founder", "ceo", "proprietor", "director"],
    "founder": ["founder", "co-founder", "ceo"],
    "cofounder": ["founder", "co-founder", "ceo"],
    "manager": ["manager", "head"],
    "director": ["director", "head"],
    "coach": ["coach", "trainer"],
    "influencer": ["influencer", "creator", "blogger"],
    "creator": ["creator", "influencer", "youtuber"],
    "blogger": ["blogger", "writer", "creator"],
}
BUSINESS_HINT = re.compile(r"\b(companies|company|agencies|stores|shops|restaurants|cafes|clubs|academies|businesses)\b", re.I)
PERSON_HINT = re.compile(r"\b(owners?|founders?|co-?founders?|managers?|directors?|ceos?|lovers?|fans?|enthusiasts?|coaches)\b", re.I)


def fallback_understand(query: str) -> QueryIntent:
    q = query.strip().rstrip(".")
    parts = re.split(r"\s+in\s+", q, maxsplit=1, flags=re.I)
    subject = parts[0].strip()
    loc_raw = parts[1].strip() if len(parts) > 1 else ""

    # "Washington DC in USA" => nested "in": split again
    city = state = country = None
    if loc_raw:
        chunks = [c.strip() for c in re.split(r"\s+in\s+|,", loc_raw, flags=re.I) if c.strip()]
        if chunks:
            city = chunks[0]
        if len(chunks) >= 2:
            country = chunks[-1]
        if len(chunks) == 3:
            state = chunks[1]
        # "London UK" / "New York USA" with no separator
        if len(chunks) == 1:
            toks = chunks[0].split()
            for n in (2, 1):
                tail = " ".join(toks[-n:]).lower()
                if len(toks) > n and tail in COUNTRY_CANON:
                    country = " ".join(toks[-n:])
                    city = " ".join(toks[:-n])
                    break
    if country:
        country = COUNTRY_CANON.get(country.lower(), country)

    m = re.search(rf"\b{AUDIENCE_SUFFIX}\b", subject, re.I)
    interest = re.sub(rf"\b{AUDIENCE_SUFFIX}\b", "", subject, flags=re.I).strip(" -,") or subject
    interest = re.sub(r"\b(of|for)\b\s*$", "", interest, flags=re.I).strip()
    role = m.group(1).lower().rstrip("s") if m else ""
    role = role.replace("co-founder", "cofounder")
    target = "business" if (BUSINESS_HINT.search(subject) and not PERSON_HINT.search(subject)) else "individual"
    loc_terms = []
    if city:
        loc_terms = [city.lower()]
        loc_terms += [t.lower().strip(".") for t in city.split() if 2 <= len(t.strip(".")) <= 3 and t.strip(".").isupper()]
        if len(city.split()) == 1:
            loc_terms = [city.lower()]
        loc_terms = list(dict.fromkeys(loc_terms))
    kws = [w for w in re.findall(r"[a-zA-Z]{3,}", interest.lower()) if w not in {"and", "the", "for", "with"}]
    return QueryIntent(
        interest=interest, audience=subject, location=Location(city=city, state=state, country=country),
        target_type=target, keywords=kws, role_terms=ROLE_MAP.get(role, []), location_terms=loc_terms, source="fallback",
    )


def is_plausible_query(q: str) -> bool:
    letters = re.sub(r"[^A-Za-z\u00c0-\u024f\u0900-\u097f\u0600-\u06ff]", "", q)
    return len(letters) >= 3 and len(q.split()) >= 2


class QueryService:
    def __init__(self, llm: LLMService, cache: TTLCache):
        self.llm, self.cache = llm, cache

    async def understand(self, query: str) -> QueryIntent:
        key = "intent:" + hashlib.sha1(query.lower().encode()).hexdigest()
        if (hit := self.cache.get(key)) is not None:
            return hit
        intent = None
        data = await self.llm.complete_json(SYSTEM, query, max_tokens=350)
        if isinstance(data, dict):
            try:
                loc = data.get("location") or {}
                intent = QueryIntent(
                    interest=str(data.get("interest") or "").strip(), audience=str(data.get("audience") or query),
                    location=Location(city=loc.get("city"), state=loc.get("state"), country=loc.get("country")),
                    target_type="business" if data.get("target_type") == "business" else "individual",
                    keywords=[str(k).lower() for k in data.get("keywords", [])][:8],
                    role_terms=[str(k).lower() for k in data.get("role_terms", [])][:8],
                    location_terms=[str(k).lower() for k in data.get("location_terms", [])][:8], source="llm",
                )
                if not intent.interest:
                    intent = None
            except Exception:
                intent = None
        if intent is None:
            intent = fallback_understand(query)
        if not intent.keywords:
            intent.keywords = [intent.interest.lower()]
        self.cache.set(key, intent)
        return intent
