import re
from typing import Optional
from urllib.parse import urlparse

from app.platforms.base import Context, SocialPlatform


class Threads(SocialPlatform):
    name = label = "Threads"
    site = "threads.com"  # threads.net still resolves; both are accepted when parsing

    def canonical(self, url: str) -> Optional[tuple[str, str]]:
        p = urlparse(url)
        if not re.search(r"(^|\.)threads\.(net|com)$", p.netloc.lower()):
            return None
        parts = [s for s in p.path.split("/") if s]
        if len(parts) != 1 or not parts[0].startswith("@"):
            return None
        h = parts[0][1:]
        if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", h):
            return None
        return f"https://www.threads.com/@{h}", h

    def queries(self, ctx: Context) -> list[str]:
        return self.site_query(ctx) + [f'site:threads.net {ctx.topic} "{ctx.city}"'.strip()]
