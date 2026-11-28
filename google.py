from app.platforms.base import Context
from app.platforms.web import WebPlatform


class Google(WebPlatform):
    """General web discovery: personal sites, club pages, portfolios. Output link = the page itself, never a SERP URL."""
    name = label = "Google"

    def queries(self, ctx: Context) -> list[str]:
        place = ctx.city or ctx.intent.location.country or ""
        who = "founder OR owner OR about" if ctx.intent.role_terms else "about OR bio OR contact"
        return [f'{ctx.topic} "{place}" {who}', f'{ctx.intent.audience} {ctx.place} personal website']
