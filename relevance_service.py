"""Evidence-based relevance. A name alone never makes a confirmed match.

score = 0.40 interest/role evidence + 0.30 location evidence + 0.20 audience fit + 0.10 authenticity.
Borderline prospects (0.30 to 0.60) can be re-checked by the LLM in ONE batched call.
"""
import re
from dataclasses import dataclass, field

from app.platforms.base import Candidate
from app.platforms.web import looks_like_person
from app.schemas import QueryIntent
from app.services.deduplication_service import Cluster
from app.services.llm_service import LLMService

SYSTEM = """You verify whether people match a search. For each item decide if the EVIDENCE text shows a real connection to the interest and the location.
Reply with ONE JSON object: {"results": [{"id": int, "relevant": bool}]}. Be strict: no evidence means false. Do not use outside knowledge."""


@dataclass
class Scored:
    cluster: Cluster
    score: float
    interest: float
    location: float
    audience: float
    evidence: str
    location_label: str | None
    reasons: list = field(default_factory=list)


def _has(text: str, term: str, strict: bool = False) -> bool:
    tail = r"(?![a-z0-9])" if strict else ""
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(term.lower())}{tail}", text))


def _frac(text: str, terms: list[str]) -> float:
    terms = [t for t in terms if t]
    if not terms:
        return 0.0
    return sum(1 for t in terms if _has(text, t)) / len(terms)


def score_cluster(cl: Cluster, intent: QueryIntent) -> Scored:
    text = " ".join(m.evidence() for m in cl.members).lower()
    kws = list(dict.fromkeys([intent.interest.lower(), *intent.keywords]))
    interest = 1.0 if any(_has(text, k) for k in kws if len(k) > 2) else 0.0
    loc_terms = intent.location_terms or ([intent.location.city.lower()] if intent.location.city else [])
    loc_hit = any(_has(text, t, strict=True) for t in loc_terms)
    country_hit = bool(intent.location.country) and _has(text, intent.location.country.lower(), strict=True)
    location = 1.0 if loc_hit else (0.4 if country_hit else 0.0)
    if intent.role_terms:
        audience = 1.0 if any(_has(text, r) for r in intent.role_terms) else 0.0
    else:
        audience = interest
    name = cl.members[0].name
    profiles = [m for m in cl.members if m.kind == "profile"]
    authentic = 1.0 if (profiles or any(m.emails for m in cl.members)) and (intent.target_type == "business" or looks_like_person(name)) else 0.5
    score = 0.40 * interest + 0.30 * location + 0.20 * audience + 0.10 * authentic
    reasons = []
    if interest:
        reasons.append("interest keyword found in public text")
    if loc_hit:
        reasons.append("location term found in public text")
    elif country_hit:
        reasons.append("country only")
    if intent.role_terms and audience:
        reasons.append("role term found")
    label = next((m.location_hint for m in cl.members if m.location_hint), None)
    if not label and loc_hit:
        label = intent.location.label() or None
    return Scored(cl, round(score, 3), interest, location, audience, text[:600], label, reasons)


class RelevanceService:
    def __init__(self, llm: LLMService, min_score: float):
        self.llm, self.min_score = llm, min_score

    async def filter(self, clusters: list[Cluster], intent: QueryIntent) -> list[Scored]:
        scored = [score_cluster(c, intent) for c in clusters]
        keep = [s for s in scored if s.score >= self.min_score and s.interest + s.audience > 0 and (s.location > 0 or not intent.location.city)]
        border = [s for s in scored if s not in keep and 0.30 <= s.score < self.min_score and s.interest > 0]
        if border and self.llm.enabled:
            payload = "\n".join(f"{i}. interest={intent.interest}; location={intent.location.label()}; EVIDENCE: {s.evidence[:350]}" for i, s in enumerate(border[:15]))
            data = await self.llm.complete_json(SYSTEM, payload, max_tokens=300)
            if isinstance(data, dict):
                for r in data.get("results", []):
                    try:
                        s = border[int(r["id"])]
                    except (KeyError, ValueError, IndexError, TypeError):
                        continue
                    if r.get("relevant") is True and s.location > 0:
                        s.reasons.append("confirmed by LLM on evidence")
                        keep.append(s)
        return sorted(keep, key=lambda s: -s.score)
