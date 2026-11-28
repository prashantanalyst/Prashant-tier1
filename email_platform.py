from app.platforms.base import Context
from app.platforms.web import WebPlatform


class EmailSource(WebPlatform):
    """Finds pages whose public text publishes an address. Addresses are only extracted from text, never generated or guessed."""
    name = label = "Email"

    def queries(self, ctx: Context) -> list[str]:
        place = ctx.city or ctx.intent.location.country or ""
        return [f'{ctx.topic} "{place}" "contact" "@gmail.com" OR "@outlook.com" OR "email me"']

    def parse(self, r, ctx):
        c = super().parse(r, ctx)
        return c if c and c.emails else None
