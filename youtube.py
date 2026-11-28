import re
from typing import Optional
from urllib.parse import urlparse

from app.platforms.base import Candidate, Context, SocialPlatform, contacts_from_text
from app.utils.normalizers import clean_person_name


class YouTube(SocialPlatform):
    """Uses the official YouTube Data API v3 when a key is set, otherwise site: search through the search provider."""
    name = label = "YouTube"
    site = "youtube.com"

    def canonical(self, url: str) -> Optional[tuple[str, str]]:
        p = urlparse(url)
        if not re.search(r"(^|\.)youtube\.com$", p.netloc.lower()):
            return None
        m = re.match(r"^/(@[A-Za-z0-9._-]{3,60}|channel/UC[\w-]{20,24}|c/[\w.-]+|user/[\w.-]+)/?$", p.path)
        if not m:
            return None
        return f"https://www.youtube.com/{m.group(1)}", m.group(1).split("/")[-1]

    def queries(self, ctx: Context) -> list[str]:
        return self.site_query(ctx)

    async def discover(self, ctx: Context) -> list[Candidate]:
        if not ctx.youtube_key or ctx.client is None:
            return await super().discover(ctx)
        params = {"part": "snippet", "type": "channel", "maxResults": min(ctx.num, 25), "key": ctx.youtube_key,
                  "q": f"{ctx.topic} {ctx.place}".strip()}
        if ctx.gl:
            params["regionCode"] = ctx.gl.upper()
        r = await ctx.client.get("https://www.googleapis.com/youtube/v3/search", params=params, timeout=ctx.timeout)
        r.raise_for_status()
        out = []
        for it in r.json().get("items", []):
            cid = it.get("id", {}).get("channelId") or it.get("snippet", {}).get("channelId")
            sn = it.get("snippet", {})
            if not cid:
                continue
            c = Candidate(platform=self.label, url=f"https://www.youtube.com/channel/{cid}", name=clean_person_name(sn.get("title", "")),
                          handle=cid, snippet=sn.get("description", ""), via={self.name})
            contacts_from_text(c, c.snippet, (ctx.gl or "").upper() or None)
            if c.name:
                out.append(c)
        return out
