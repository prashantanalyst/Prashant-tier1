from app.platforms.base import Context
from app.platforms.web import WebPlatform


class WhatsApp(WebPlatform):
    """No public WhatsApp directory exists. We only surface wa.me / api.whatsapp.com links that people publish on their own pages."""
    name = label = "WhatsApp"

    def queries(self, ctx: Context) -> list[str]:
        place = ctx.city or ctx.intent.location.country or ""
        return [f'{ctx.topic} "{place}" "wa.me" OR "api.whatsapp.com/send" OR "chat on whatsapp"']

    def parse(self, r, ctx):
        c = super().parse(r, ctx)
        return c if c and c.whatsapp else None
