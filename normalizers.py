import re
import unicodedata
from urllib.parse import urlparse, urlunparse


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm_name(name: str) -> str:
    name = strip_accents(name or "").lower()
    name = re.sub(r"[^a-z0-9 ]+", " ", name)
    return " ".join(name.split())


def name_tokens(name: str) -> list[str]:
    return [t for t in norm_name(name).split() if len(t) > 1]


def norm_handle(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (h or "").lower())


def norm_url(url: str) -> str:
    p = urlparse(url.strip())
    host = p.netloc.lower().removeprefix("www.").removeprefix("m.")
    path = p.path.rstrip("/")
    return urlunparse(("https", host, path, "", "", ""))


def clean_person_name(title: str) -> str:
    """Pull a likely display name out of a search-result title."""
    t = re.split(r"\s[\-|/\u2013\u2014\u00b7\u2022@]\s|:", title or "")[0]
    t = re.sub(r"\s*\(.*?\)", "", t)
    t = re.sub(r"[^\w .'\u00c0-\u024f-]", "", t).strip()
    return " ".join(t.split())


COUNTRY_GL = {
    "usa": "us", "us": "us", "united states": "us", "uk": "gb", "united kingdom": "gb", "england": "gb",
    "india": "in", "uae": "ae", "united arab emirates": "ae", "canada": "ca", "australia": "au",
    "germany": "de", "france": "fr", "singapore": "sg", "pakistan": "pk", "saudi arabia": "sa",
}

COUNTRY_CANON = {
    "usa": "USA", "us": "USA", "u.s.": "USA", "u.s.a.": "USA", "united states": "USA", "america": "USA",
    "uk": "UK", "u.k.": "UK", "united kingdom": "UK", "britain": "UK", "england": "UK",
    "uae": "UAE", "united arab emirates": "UAE", "india": "India", "canada": "Canada", "australia": "Australia",
}


def country_code(country: str | None) -> str | None:
    return COUNTRY_GL.get((country or "").strip().lower())
