import re
from typing import Optional
from urllib.parse import parse_qs, urlparse

from app.platforms.base import Context, SocialPlatform

RESERVED = {"groups", "events", "watch", "marketplace", "photo", "photos", "posts", "videos", "share", "sharer", "story.php", "permalink.php", "hashtag", "public", "pages", "login", "reel", "gaming", "stories", "policies", "help", "business"}


class Facebook(SocialPlatform):
    name = label = "Facebook"
    site = "facebook.com"

    def canonical(self, url: str) -> Optional[tuple[str, str]]:
        p = urlparse(url)
        if not re.search(r"(^|\.)facebook\.com$", p.netloc.lower()):
            return None
        parts = [s for s in p.path.split("/") if s]
        if parts == ["profile.php"]:
            pid = parse_qs(p.query).get("id", [""])[0]
            return (f"https://www.facebook.com/profile.php?id={pid}", pid) if pid.isdigit() else None
        if len(parts) != 1 or parts[0].lower() in RESERVED or not re.fullmatch(r"[A-Za-z0-9.\-]{3,80}", parts[0]):
            return None
        return f"https://www.facebook.com/{parts[0]}", parts[0]

    def queries(self, ctx: Context) -> list[str]:
        return self.site_query(ctx)
