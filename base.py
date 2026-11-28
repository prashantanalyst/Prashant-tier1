import re
from dataclasses import dataclass, field
from typing import Optional

from app.schemas import QueryIntent
from app.services.search_service import SearchResult, SearchService
from app.utils.normalizers import clean_person_name, country_code, norm_url
from app.utils.validators import extract_emails, extract_phones, extract_whatsapp


@dataclass
class Candidate:
    platform: str                 # output label: LinkedIn, X, ... or "Web"
    url: str
    name: str
    handle: str = ""
    kind: str = "profile"         # profile | web
    snippet: str = ""
    via: set = field(default_factory=set)       # which discovery modules found it
    emails: list = field(default_factory=list)
    phones: list = field(default_factory=list)
    whatsapp: list = field(default_factory=list)
    outbound: dict = field(default_factory=dict)  # normalized url -> platform label (links found on its own page)
    page_text: str = ""
    location_hint: str = ""

    def evidence(self) -> str:
        return f"{self.name} {self.snippet} {self.page_text[:1500]}"


@dataclass
class Context:
    intent: QueryIntent
    search: SearchService
    num: int
    youtube_key: str = ""
    client: Optional[object] = None
    timeout: float = 12.0

    @property
    def gl(self):
        return country_code(self.intent.location.country)

    @property
    def city(self) -> str:
        return self.intent.location.city or ""

    @property
    def place(self) -> str:
        return " ".join(p for p in (self.intent.location.city, self.intent.location.country) if p)

    @property
    def topic(self) -> str:
        role = self.intent.role_terms[0] if self.intent.role_terms else ""
        return f"{self.intent.interest} {role}".strip()


LOC_RE = re.compile(r"(?:Location|Based in|Lives in)\s*[:\-]\s*([A-Za-z][^\u00b7|\n.]{2,60})", re.I)


def contacts_from_text(c: Candidate, text: str, region: str | None) -> None:
    for e in extract_emails(text):
        if e not in c.emails:
            c.emails.append(e)
    for w in extract_whatsapp(text):
        if w not in c.whatsapp:
            c.whatsapp.append(w)
    for p in extract_phones(text, region):
        if p not in c.phones:
            c.phones.append(p)


class Platform:
    """Independent discovery module. One failing platform never affects the others."""
    name = ""
    label = ""  # output platform name

    def queries(self, ctx: Context) -> list[str]:
        raise NotImplementedError

    def parse(self, r: SearchResult, ctx: Context) -> Optional[Candidate]:
        raise NotImplementedError

    async def discover(self, ctx: Context) -> list[Candidate]:
        out: dict[str, Candidate] = {}
        for q in self.queries(ctx):
            for r in await ctx.search.search(q, ctx.num, ctx.gl):
                c = self.parse(r, ctx)
                if c and c.url not in out:
                    c.via.add(self.name)
                    out[c.url] = c
        return list(out.values())


class SocialPlatform(Platform):
    """Search-result -> profile candidate for platforms that have stable profile URL shapes."""
    site = ""           # e.g. instagram.com
    host_re = ""        # regex for hostname
    reserved: set = set()
    handle_re = r"[A-Za-z0-9._-]{2,60}"

    def canonical(self, url: str) -> Optional[tuple[str, str]]:
        raise NotImplementedError

    def parse(self, r: SearchResult, ctx: Context) -> Optional[Candidate]:
        got = self.canonical(r.link)
        if not got:
            return None
        url, handle = got
        name = clean_person_name(r.title)
        if not name or name.lower() in {self.label.lower(), "login", "log in", "sign up"}:
            return None
        c = Candidate(platform=self.label, url=url, name=name, handle=handle, snippet=r.snippet)
        contacts_from_text(c, f"{r.title} {r.snippet}", (ctx.gl or "").upper() or None)
        if (m := LOC_RE.search(r.snippet or "")):
            c.location_hint = m.group(1).strip()
        return c

    def site_query(self, ctx: Context, extra: str = "") -> list[str]:
        place = ctx.city or ctx.intent.location.country or ""
        return [
            f'site:{self.site} {ctx.topic} "{place}" {extra}'.strip(),
            f'site:{self.site} {ctx.intent.interest} {ctx.place} {ctx.intent.audience}'.strip(),
        ]
