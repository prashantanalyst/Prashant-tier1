import re
from typing import Optional
from urllib.parse import urlparse

from app.platforms.base import Context, SocialPlatform

RESERVED = {"i", "search", "hashtag", "home", "explore", "intent", "share", "login", "signup", "settings", "tos", "privacy", "messages", "notifications", "compose", "about", "download"}


class XPlatform(SocialPlatform):
    name = label = "X"
    site = "x.com"

    def canonical(self, url: str) -> Optional[tuple[str, str]]:
        p = urlparse(url)
        if not re.search(r"(^|\.)(x|twitter)\.com$", p.netloc.lower()):
            return None
        parts = [s for s in p.path.split("/") if s]
        if len(parts) != 1:  # tweets (/user/status/..), lists etc. are not profiles
            return None
        h = parts[0]
        if h.lower() in RESERVED or not re.fullmatch(r"[A-Za-z0-9_]{1,15}", h):
            return None
        return f"https://x.com/{h}", h

    def queries(self, ctx: Context) -> list[str]:
        return self.site_query(ctx)
