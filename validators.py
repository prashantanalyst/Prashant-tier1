import ipaddress
import re
import socket
from urllib.parse import urlparse

import phonenumbers

EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}(?![\w-])")
WA_RE = re.compile(
    r"https?://(?:wa\.me/\+?\d{7,15}|api\.whatsapp\.com/send\?phone=\+?\d{7,15}|chat\.whatsapp\.com/[A-Za-z0-9]{10,})[^\s\"'<>)]*",
    re.I,
)
PHONE_CAND_RE = re.compile(r"(?<![\w/])(\+?\d[\d\s().-]{7,18}\d)(?![\w/])")

_BAD_EMAIL_DOMAINS = {"example.com", "domain.com", "email.com", "sentry.io", "wixpress.com"}
_BAD_EMAIL_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")


def is_valid_email(e: str) -> bool:
    e = e.strip().lower()
    if not EMAIL_RE.fullmatch(e) or e.endswith(_BAD_EMAIL_EXT):
        return False
    return e.split("@")[1] not in _BAD_EMAIL_DOMAINS


def extract_emails(text: str) -> list[str]:
    out, seen = [], set()
    for m in EMAIL_RE.findall(text or ""):
        e = m.lower().strip(".")
        if is_valid_email(e) and e not in seen:
            seen.add(e)
            out.append(e)
    return out


def extract_whatsapp(text: str) -> list[str]:
    out, seen = [], set()
    for m in WA_RE.findall(text or ""):
        m = m.rstrip(".,;")
        if m not in seen:
            seen.add(m)
            out.append(m)
    return out


def extract_phones(text: str, region: str | None = None) -> list[str]:
    """Return E.164 numbers that parse AND validate. Never guesses missing digits."""
    out, seen = [], set()
    for cand in PHONE_CAND_RE.findall(text or ""):
        try:
            num = phonenumbers.parse(cand, None if cand.strip().startswith("+") else region)
        except phonenumbers.NumberParseException:
            continue
        if phonenumbers.is_valid_number(num):
            e164 = phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)
            if e164 not in seen:
                seen.add(e164)
                out.append(e164)
    return out


def is_public_http_url(url: str) -> bool:
    """SSRF guard: http(s) only, no private / loopback / link-local targets."""
    try:
        p = urlparse(url)
        if p.scheme not in ("http", "https") or not p.hostname:
            return False
        for info in socket.getaddrinfo(p.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except Exception:
        return False
