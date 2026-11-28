import re
from typing import Optional
from urllib.parse import urlparse

from app.platforms.base import Context, SocialPlatform


class LinkedIn(SocialPlatform):
    name = label = "LinkedIn"
    site = "linkedin.com/in"

    def canonical(self, url: str) -> Optional[tuple[str, str]]:
        p = urlparse(url)
        if not re.search(r"(^|\.)linkedin\.com$", p.netloc.lower()):
            return None
        m = re.match(r"^/(in|company)/([^/?#]+)/?", p.path)
        if not m:
            return None
        return f"https://www.linkedin.com/{m.group(1)}/{m.group(2)}", m.group(2)

    def queries(self, ctx: Context) -> list[str]:
        base = "linkedin.com/company" if ctx.intent.target_type == "business" else "linkedin.com/in"
        place = ctx.city or ctx.intent.location.country or ""
        return [f'site:{base} {ctx.topic} "{place}"', f'site:{base} {ctx.intent.interest} {ctx.place}']
