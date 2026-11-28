import re
from typing import Optional
from urllib.parse import urlparse

from app.platforms.base import Context, SocialPlatform

RESERVED = {"p", "reel", "reels", "explore", "stories", "tv", "accounts", "directory", "about", "legal", "web", "tags", "locations", "challenge"}


class Instagram(SocialPlatform):
    name = label = "Instagram"
    site = "instagram.com"

    def canonical(self, url: str) -> Optional[tuple[str, str]]:
        p = urlparse(url)
        if not re.search(r"(^|\.)instagram\.com$", p.netloc.lower()):
            return None
        parts = [s for s in p.path.split("/") if s]
        if len(parts) != 1:
            return None
        h = parts[0]
        if h.lower() in RESERVED or not re.fullmatch(r"[A-Za-z0-9._]{1,30}", h):
            return None
        return f"https://www.instagram.com/{h}", h

    def queries(self, ctx: Context) -> list[str]:
        return self.site_query(ctx)
