import httpx
import pytest

from app.platforms import REGISTRY
from app.platforms.base import Candidate
from app.schemas import ProspectResponse
from app.services.deduplication_service import consolidate
from app.services.llm_service import LLMService
from app.services.query_service import fallback_understand, is_plausible_query
from app.utils.validators import extract_emails, extract_phones, extract_whatsapp, is_public_http_url
from tests.conftest import FakeProvider, make_settings

Q = "Football lovers in Washington DC in USA"


# ---------- validators ----------
def test_email_phone_whatsapp_validation():
    assert extract_emails("a@b.com, bad@, x@example.com, pic@2x.png") == ["a@b.com"]
    assert extract_phones("call +1 202 555 0143 or 12345", "US") == ["+12025550143"]
    assert extract_phones("order id 99999999999999", "US") == []
    assert extract_whatsapp("see https://wa.me/12025550143?text=hi.") == ["https://wa.me/12025550143?text=hi"]


def test_ssrf_guard():
    assert not is_public_http_url("http://127.0.0.1/admin")
    assert not is_public_http_url("http://169.254.169.254/latest/meta-data")
    assert not is_public_http_url("file:///etc/passwd")
    assert not is_public_http_url("http://localhost:4000")


# ---------- query understanding ----------
@pytest.mark.parametrize("q,interest,city,country,role", [
    (Q, "Football", "Washington DC", "USA", False),
    ("Digital marketing agency owners in New York USA", "Digital marketing agency", "New York", "USA", True),
    ("Startup founders in London UK", "Startup", "London", "UK", True),
    ("Cricket lovers in Ahmedabad India", "Cricket", "Ahmedabad", "India", False),
    ("Restaurant owners in Dubai UAE", "Restaurant", "Dubai", "UAE", True),
])
def test_fallback_understanding(q, interest, city, country, role):
    i = fallback_understand(q)
    assert (i.interest, i.location.city, i.location.country) == (interest, city, country)
    assert bool(i.role_terms) == role and i.target_type == "individual"


def test_plausibility():
    assert is_plausible_query(Q)
    assert not is_plausible_query("???") and not is_plausible_query("asdf")


# ---------- platform URL rules ----------
@pytest.mark.parametrize("name,url,ok", [
    ("Instagram", "https://www.instagram.com/jordan/", True), ("Instagram", "https://www.instagram.com/p/ABC/", False),
    ("X", "https://twitter.com/jordan", True), ("X", "https://x.com/jordan/status/1", False), ("X", "https://x.com/search", False),
    ("LinkedIn", "https://in.linkedin.com/in/jordan-r", True), ("LinkedIn", "https://www.linkedin.com/posts/x", False),
    ("Facebook", "https://www.facebook.com/jordan.r", True), ("Facebook", "https://www.facebook.com/groups/abc", False),
    ("Threads", "https://www.threads.net/@jordan", True), ("Threads", "https://www.threads.net/@jordan/post/1", False),
    ("YouTube", "https://www.youtube.com/@jordan", True), ("YouTube", "https://www.youtube.com/watch?v=abc", False),
])
def test_profile_url_shapes(name, url, ok):
    p = next(p for p in REGISTRY if p.name == name)
    assert bool(p.canonical(url)) is ok


# ---------- deduplication ----------
def cand(platform, name, url, handle="", **kw):
    return Candidate(platform=platform, url=url, name=name, handle=handle, **kw)


def test_namesakes_are_not_merged():
    a = cand("LinkedIn", "John Smith", "https://linkedin.com/in/john-smith-seattle", "john-smith-seattle", snippet="Seattle engineer")
    b = cand("Instagram", "John Smith", "https://instagram.com/jsmith_dc", "jsmith_dc", snippet="football dc")
    assert len(consolidate([a, b], ["dc"])) == 2


def test_same_name_similar_handle_needs_location_corroboration():
    a = cand("LinkedIn", "Pat Kim", "https://linkedin.com/in/pat-kim-sea", "pat-kim-sea", snippet="Seattle engineer")
    b = cand("Instagram", "Pat Kim", "https://instagram.com/patkim.dc", "patkim.dc", snippet="football dc")
    assert len(consolidate([a, b], ["dc"])) == 2
    a.snippet = "Football coach in DC"
    assert len(consolidate([a, b], ["dc"])) == 1


def test_name_plus_handle_merges():
    a = cand("LinkedIn", "Jordan Rivers", "https://linkedin.com/in/jordanrivers", "jordanrivers")
    b = cand("Instagram", "Jordan Rivers", "https://instagram.com/jordan.rivers_dc", "jordan.rivers_dc")
    assert len(consolidate([a, b], [])) == 1


def test_shared_email_merges_and_same_platform_conflict_blocks_name_merge():
    a = cand("Instagram", "Sam Lee", "https://instagram.com/samlee", "samlee", emails=["sam@mail.com"])
    w = cand("Web", "Sam Lee", "https://samlee.example", kind="web", emails=["sam@mail.com"])
    assert len(consolidate([a, w], [])) == 1
    x1 = cand("X", "Ann Ray", "https://x.com/annray", "annray")
    x2 = cand("X", "Ann Ray", "https://x.com/annray2", "annray2")
    assert len(consolidate([x1, x2], [])) == 2


# ---------- LLM service ----------
@pytest.mark.asyncio
@pytest.mark.parametrize("provider,body", [
    ("anthropic", {"content": [{"type": "text", "text": '```json\n{"a": 1}\n```'}]}),
    ("gemini", {"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}]}),
    ("openai", {"choices": [{"message": {"content": 'Sure! {"a": 1}'}}]}),
])
async def test_llm_providers_parse_json(provider, body):
    s = make_settings(llm_provider=provider, anthropic_api_key="k", gemini_api_key="k", openai_api_key="k")
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    assert await LLMService(s, client).complete_json("sys", "user") == {"a": 1}


@pytest.mark.asyncio
async def test_llm_failure_returns_none_and_pipeline_falls_back():
    s = make_settings(llm_provider="anthropic", anthropic_api_key="k")
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(400, text="bad")))
    assert await LLMService(s, client).complete_json("s", "u") is None


# ---------- API end to end (fake search provider + mocked web) ----------
def test_end_to_end_consolidation_and_filtering(api):
    c = api(FakeProvider())
    r = c.post("/prospect-discovery", json={"query": Q})
    assert r.status_code == 200
    body = r.json()
    ProspectResponse.model_validate(body)  # exact response contract
    assert body["success"] is True and body["query"] == Q
    assert body["total_prospects"] == len(body["prospects"])
    by = {p["name"]: p for p in body["prospects"]}

    jr = by["Jordan Rivers"]
    plats = {l["platform"]: l["link"] for l in jr["social_link"]}
    assert {"LinkedIn", "Instagram", "X", "YouTube", "Google", "Email", "WhatsApp", "Phone"} <= set(plats)
    assert plats["Email"] == "mailto:jordan.rivers.dc@gmail.com" and plats["WhatsApp"] == "https://wa.me/12025550143"
    assert plats["Phone"] == "tel:+12025550143" and plats["X"] == "https://x.com/jrivers_dc"
    assert "trap.com" not in str(body), "script content must never leak into contacts"
    assert jr["location"]

    assert "Casey Lee" in by                                 # facebook-only prospect
    assert "Taylor Brooks" not in by                         # irrelevant interest filtered
    pats = [p for p in body["prospects"] if p["name"] == "Pat Kim"]
    assert len(pats) == 1                                    # DC football Pat Kim kept, Seattle engineer namesake dropped
    assert [l["platform"] for l in pats[0]["social_link"]] == ["Instagram"]   # Seattle LinkedIn namesake NOT merged in
    all_links = [l["link"] for p in body["prospects"] for l in p["social_link"]]
    assert len(all_links) == len(set(all_links))             # no duplicate links
    assert not any(x in str(body) for x in ("/posts/", "/p/ABC", "/status/", "listicle.example", "wikipedia", "groups/"))


def test_one_failing_platform_does_not_break_request(api):
    c = api(FakeProvider(fail_on=("threads", "site:instagram")))
    r = c.post("/prospect-discovery?debug=true", json={"query": Q})
    assert r.status_code == 200
    st = r.json()["debug"]["platform_status"]
    assert st["Threads"]["status"] == "failed" and st["Instagram"]["status"] == "failed" and st["LinkedIn"]["status"] == "ok"
    assert r.json()["total_prospects"] >= 1


def test_all_platforms_down_is_502(api):
    r = api(FakeProvider(all_fail=True)).post("/prospect-discovery", json={"query": Q})
    assert r.status_code == 502 and r.json()["success"] is False


def test_no_search_key_is_503_not_fake_data(api):
    r = api(None).post("/prospect-discovery", json={"query": Q})
    assert r.status_code == 503 and "SERPER_API_KEY" in r.json()["error"]


@pytest.mark.parametrize("payload", [{}, {"query": ""}, {"query": "??"}, {"query": "asdf"}, {"q": "x"}])
def test_invalid_input_is_422(api, payload):
    r = api(FakeProvider()).post("/prospect-discovery", json=payload)
    assert r.status_code == 422 and r.json()["success"] is False


def test_cache_avoids_repeat_search_calls(api):
    p = FakeProvider()
    c = api(p)
    c.post("/prospect-discovery", json={"query": Q})
    n = len(p.queries)
    c.post("/prospect-discovery", json={"query": Q})
    assert len(p.queries) == n
