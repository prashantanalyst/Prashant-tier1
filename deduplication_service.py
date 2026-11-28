"""Entity resolution: merge profiles of the same person, refuse to merge namesakes.

Hard signals (shared verified contact, page that links to the profile) merge on their own once names are compatible.
Soft signals (name, handle, location) are scored and must clear a conservative threshold.
"""
from dataclasses import dataclass, field
import re
from difflib import SequenceMatcher
from itertools import combinations

from app.platforms.base import Candidate
from app.utils.normalizers import name_tokens, norm_handle, norm_name, norm_url

THRESHOLD = 0.7


@dataclass
class Cluster:
    members: list[Candidate] = field(default_factory=list)

    @property
    def platforms(self) -> dict[str, set]:
        d: dict[str, set] = {}
        for m in self.members:
            if m.kind == "profile":
                d.setdefault(m.platform, set()).add(norm_url(m.url))
        return d


def _name_compat(a: Candidate, b: Candidate) -> float:
    ta, tb = name_tokens(a.name), name_tokens(b.name)
    if not ta or not tb:
        return 0.0
    if norm_name(a.name) == norm_name(b.name) and len(ta) >= 2:
        return 0.5
    if len(ta) >= 2 and len(tb) >= 2 and ta[0] == tb[0] and ta[-1] == tb[-1]:
        return 0.4
    if len(ta) >= 2 and len(tb) >= 2 and ta[-1] == tb[-1] and ta[0][0] == tb[0][0] and (len(ta[0]) == 1 or len(tb[0]) == 1):
        return 0.25
    return 0.0


def _handle_signal(a: Candidate, b: Candidate) -> float:
    """Handles must resemble EACH OTHER. A handle that merely contains the (shared) name proves nothing."""
    ha, hb = norm_handle(a.handle), norm_handle(b.handle)
    if not ha or not hb:
        return 0.0
    if ha == hb:
        return 0.35 if len(ha) >= 6 else 0.15
    m = SequenceMatcher(None, ha, hb).find_longest_match(0, len(ha), 0, len(hb))
    if m.size >= 6 and m.size / min(len(ha), len(hb)) >= 0.7:
        return 0.3
    return 0.0


def _loc_signal(a: Candidate, b: Candidate, terms: list[str]) -> float:
    ea, eb = a.evidence().lower(), b.evidence().lower()
    def hit(text: str) -> bool:
        return any(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", text) for t in terms)

    ina, inb = hit(ea), hit(eb)
    return 0.15 if ina and inb else 0.0


def pair_score(a: Candidate, b: Candidate, loc_terms: list[str]) -> float:
    ncompat = _name_compat(a, b)
    shared_contact = bool((set(a.emails) & set(b.emails)) or (set(a.phones) & set(b.phones)) or (set(a.whatsapp) & set(b.whatsapp)))
    if shared_contact and (ncompat > 0 or a.kind == "web" or b.kind == "web"):
        return 1.0
    ua, ub = norm_url(a.url), norm_url(b.url)
    # a person's own page lists their profile: needs at least a partial name agreement to avoid link-farm pages
    if (ub in a.outbound or ua in b.outbound) and ncompat > 0:
        return 1.0
    shared_out = set(a.outbound) & set(b.outbound)
    if shared_out and ncompat >= 0.4:
        return 0.9
    if ncompat == 0:
        return 0.0
    hs, ls = _handle_signal(a, b), _loc_signal(a, b, loc_terms)
    score = ncompat + hs + ls
    # Same name + similar handle stem is exactly what two namesakes look like. Require independent corroboration:
    # an identical handle, or location evidence on BOTH sides (when the query has a location at all).
    identical_handle = norm_handle(a.handle) == norm_handle(b.handle) and len(norm_handle(a.handle)) >= 6
    if loc_terms and not (identical_handle or ls > 0):
        score = min(score, 0.6)
    return score


def consolidate(cands: list[Candidate], loc_terms: list[str]) -> list[Cluster]:
    # collapse exact URL duplicates first
    by_url: dict[str, Candidate] = {}
    for c in cands:
        k = norm_url(c.url)
        if k in by_url:
            m = by_url[k]
            m.via |= c.via
            for attr in ("emails", "phones", "whatsapp"):
                for v in getattr(c, attr):
                    if v not in getattr(m, attr):
                        getattr(m, attr).append(v)
            m.snippet = m.snippet or c.snippet
        else:
            by_url[k] = c
    items = list(by_url.values())
    clusters = [Cluster([c]) for c in items]
    idx = {id(c): i for i, c in enumerate(items)}
    owner = list(range(len(items)))

    def find(i):
        while owner[i] != i:
            owner[i] = owner[owner[i]]
            i = owner[i]
        return i

    pairs = sorted(((pair_score(a, b, loc_terms), a, b) for a, b in combinations(items, 2)), key=lambda t: -t[0])
    groups: dict[int, Cluster] = {i: clusters[i] for i in range(len(items))}
    for score, a, b in pairs:
        if score < THRESHOLD:
            break
        ra, rb = find(idx[id(a)]), find(idx[id(b)])
        if ra == rb:
            continue
        ga, gb = groups[ra], groups[rb]
        pa, pb = ga.platforms, gb.platforms
        # one person, one profile per platform: reject merges that would put two different profiles of a platform together
        if any(p in pb and pa[p] != pb[p] for p in pa):
            continue
        ga.members += gb.members
        owner[rb] = ra
        del groups[rb]
    return list(groups.values())
