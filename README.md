# AI Prospect Discovery API

FastAPI service that takes a natural-language query such as `Football lovers in Washington DC in USA`, works out the interest, audience and location, searches nine kinds of public sources, merges profiles that belong to the same person, validates public contact details and returns clean JSON.

```
POST http://localhost:4000/prospect-discovery      {"query": "Football lovers in Washington DC in USA"}
GET  http://localhost:4000/docs                    Swagger UI
GET  http://localhost:4000/health
POST /prospect-discovery?debug=true                adds intent, per-platform status, scores, call counts
```

## How it works

```
query -> validate -> LLM intent (cached) -> per-platform search queries
      -> 9 independent platform modules (parallel, own timeout, own failure state)
      -> fetch public web pages only (robots.txt + SSRF guard) -> extract email / phone / WhatsApp / cross-links
      -> entity resolution (merge same person, never merge namesakes)
      -> evidence-based relevance filter (optional single batched LLM check for borderline cases)
      -> Pydantic-validated JSON
```

| Module | Folder | Notes |
|---|---|---|
| Query understanding | `services/query_service.py` | LLM returns interest, audience, city/state/country, target type, keywords, role terms. If the LLM is down or unconfigured, a deterministic parser takes over, so the API still works. |
| Search | `services/search_service.py` | Serper (Google results) and optional Brave. Retry with backoff on 429/5xx, concurrency cap, TTL cache, provider fallback. |
| Platforms | `platforms/*.py` | One file per platform. Add a platform by writing one class and adding it to `platforms/__init__.py`. |
| Page extraction | `services/profile_extractor.py` | Public websites only. Parses `mailto:`, `tel:`, `wa.me`, JSON-LD Person/Organization and links to social profiles. |
| Deduplication | `services/deduplication_service.py` | See "Matching rules". |
| Relevance | `services/relevance_service.py` | Interest, location, audience, authenticity, all from retrieved text. |
| Validation | `utils/validators.py` | Email regex plus junk filter, phone numbers via `phonenumbers` (must be a valid real number), WhatsApp link shapes, SSRF guard. |

## Platform support (honest status)

None of these networks offers a public "find people by interest and city" API. So discovery works through the search index, and only public data is touched. Nothing logs in, nothing bypasses a login wall, nothing scrapes the social sites themselves.

| Platform | How it is discovered | Limitation |
|---|---|---|
| Google | Serper search results, then the person's own public site is fetched | Needs `SERPER_API_KEY` |
| LinkedIn | `site:linkedin.com/in` search, profile URL and snippet only | Snippet only, no profile scraping. Coverage depends on what the search index holds |
| X | `site:x.com` search, handle URLs only (tweets rejected) | Same as above |
| Instagram | `site:instagram.com` search, profile URLs only (posts and reels rejected) | Index coverage of Instagram is thin, expect fewer hits |
| Facebook | `site:facebook.com` search, public profiles and pages (groups, posts, events rejected) | Same as above |
| Threads | `site:threads.com` and `threads.net` search | Thinnest coverage of the social platforms |
| YouTube | Official YouTube Data API v3 if `YOUTUBE_API_KEY` is set, else `site:` search | Channel URLs only |
| WhatsApp | No public directory exists. Only `wa.me` / `api.whatsapp.com/send` links that people publish on their own pages | Will often be empty |
| Email | Only addresses that appear in public page text, JSON-LD or search snippets. Never generated, never guessed | Often empty |

"Verified" in this project means: the URL was returned by the search provider, matches a strict profile-URL shape for that platform, and (for contacts) passed format validation and sat on that person's own page or bio. Social profile pages are not fetched, so liveness of a profile is not checked. This is stated openly because the alternative would be scraping behind login walls, which is out of bounds.

**Phone numbers.** The brief says phone numbers must appear inside `social_link` but defines no platform name for them. They are returned as `{"platform": "Phone", "link": "tel:+E164"}`. WhatsApp is only returned when a real `wa.me` link is published; a phone number is never converted into a WhatsApp link by assumption.

## Matching rules (duplicate detection)

A single wrong merge is worse than a missed one, so the rules are conservative.

* Shared verified email, phone or WhatsApp link, plus a compatible name: merge.
* A person's own page links to the profile and the name is compatible: merge.
* Otherwise a score: exact full name 0.50, first and last name match 0.40, similar handle 0.30 to 0.35, location evidence on both sides 0.15. Merge at 0.70 or more.
* Same name and a similar handle stem is not enough. It also needs an identical handle or location evidence on both sides, which stops "Pat Kim, Seattle engineer" merging into "Pat Kim, DC football fan".
* A cluster can never hold two different profiles of the same platform.

## Relevance

`score = 0.40 interest + 0.30 location + 0.20 audience + 0.10 authenticity`, all computed from retrieved public text (snippets, bios, page text). A prospect needs interest or role evidence, location evidence when the query has a city, and a score of at least `MIN_RELEVANCE_SCORE` (0.45). A name alone never qualifies. Borderline prospects (0.30 to 0.45) go to the LLM in one batched call that sees only the evidence text and must say "no" without evidence.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill SERPER_API_KEY and one LLM key
set -a; source .env; set +a
uvicorn app.main:app --host 0.0.0.0 --port 4000
```

Without `SERPER_API_KEY` the endpoint answers `503` with a clear message. It never returns invented data.

Run the five required queries and save logs to `docs/`:

```bash
python scripts/run_test_queries.py http://localhost:4000
python scripts/benchmark_llm.py      # measures latency and JSON validity on your keys
```

Tests (no network or keys needed, all search and web traffic is mocked):

```bash
pytest -q        # 39 tests
```

## Error handling

| Situation | Response |
|---|---|
| Missing or malformed body, junk query | `422 {"success": false, "error": ...}` |
| No search key configured | `503` |
| One platform fails or times out | Request still succeeds, `debug=true` shows which platform failed and why |
| Every platform fails | `502` with per-platform reasons |
| LLM down or returns bad JSON | Retries, then deterministic fallback parser, request still succeeds |

## Cost and speed controls

1. Query understanding is cached by query text, so repeat queries cost zero LLM tokens.
2. Whole responses and every search call are cached (`CACHE_TTL_SECONDS`).
3. Contact extraction, URL validation, deduplication and first-pass relevance are deterministic code, no LLM.
4. The LLM only sees: the raw query (once) and, for borderline cases only, one batched call of at most 15 short evidence snippets.
5. At most two search queries per platform and `MAX_PAGES_TO_FETCH` page fetches per request.
6. Small cheap model for both tasks, temperature 0, `max_tokens` capped.

## LLM research (prices checked 29 Nov 2026)

Per 1M tokens, standard API, text.

| Provider | Model | Input | Output | Context | JSON output | Notes |
|---|---|---|---|---|---|---|
| Anthropic | `claude-haiku-5-5` | $0.10 | $0.50 | 1M | Prompted JSON, parsed and retried | Released 7 Oct 2026. These rates apply to prompts up to 100K tokens (this app sends about 2K). Batch API 50% off |
| OpenAI | `gpt-6-luna` | $0.10 | $0.50 | about 1.05M | `response_format: json_object` | Released 22 Sep 2026. Same price as Haiku 5.5 |
| Google | `gemini-3.5-flash-lite` | $0.30 | $2.50 | about 1M | `responseMimeType: application/json` | Reported around 350 output tokens/s by Artificial Analysis (third-party, not measured here) |
| Anthropic | `claude-sonnet-5-5` | $2.00 | $10.00 | 1M | Prompted JSON | Not needed for this workload, shown as the "quality ceiling" reference |

Sources: ai.google.dev/gemini-api/docs/pricing, platform.claude.com/docs/en/about-claude/pricing, VentureBeat and Simon Willison coverage of the GPT-6 launch (22 Sep 2026), Hardwareluxx on Gemini 3.5 Flash-Lite. Verify against the provider pages on the day you deploy, prices in this market are moving fast.

### Estimated usage per discovery request (estimates, not measurements)

| Step | Input tokens | Output tokens |
|---|---|---|
| Query understanding (system prompt about 250, query about 20) | about 300 | about 130 |
| Borderline relevance check (one batch, up to 15 snippets) | about 1,800 | about 100 |
| Total, worst case | about 2,100 | about 230 |

| Model | Cost per request (worst case) | Cost per request, repeat query (intent cached) |
|---|---|---|
| Claude Haiku 5.5 | about $0.0003 | about $0.0002 |
| GPT-6 Luna | about $0.0003 | about $0.0002 |
| Gemini 3.5 Flash-Lite | about $0.0012 | about $0.0009 |
| Claude Sonnet 5.5 | about $0.0065 | about $0.0050 |

The LLM is not where the money goes. Each request makes roughly 15 to 18 search calls (nine platforms, up to two queries each, fewer on cache hits), so search-provider pricing dominates cost and latency. Check your Serper or Brave plan.

### Recommendation

* **Primary: Anthropic `claude-haiku-5-5`.** Tied with GPT-6 Luna on price and cheapest of the options that were tested on paper. The tasks are small (extract a few fields, answer yes/no on a snippet), so a frontier model buys nothing. It is also the model I would trust least to wander off the JSON schema, but that is a judgement, not a benchmark.
* **Fallback: OpenAI `gpt-6-luna`** (same price, different vendor, so an outage at one does not stop the service). Gemini 3.5 Flash-Lite is the third option, about 4x the cost but fine if you already hold Google credits.
* **Expected latency (estimate):** about 1 to 2 s for query understanding, and 8 to 20 s end to end, dominated by searches and page fetches that run in parallel. No benchmark of accuracy or speed was run for this write-up. `scripts/benchmark_llm.py` measures median and p95 latency, JSON validity and location accuracy on your own keys, paste its output below before you submit.

```
(paste benchmark_llm.py output here)
```

Switch model with env vars only: `LLM_PROVIDER=openai LLM_MODEL=gpt-6-luna`.

## Deployment

`Dockerfile` and `render.yaml` are included (Render, Railway, Fly.io or any Docker host). Set `SERPER_API_KEY`, `LLM_PROVIDER`, the matching LLM key, and expose `/docs`. The container listens on `$PORT` (default 4000).

## Sample output

`docs/sample_response_FIXTURE_DATA.json` is produced by the test fixtures (invented people on reserved `.example` domains) to show the response shape and the merge behaviour. It is **not** live discovery output. Live results for the five test queries come from `scripts/run_test_queries.py` once your keys are set.

## Known limitations

* Results are only as good as the search index. Expect LinkedIn and Google to carry most hits, Instagram, Facebook and Threads far fewer.
* WhatsApp and Email are frequently empty by design.
* Snippets can be stale. The `location` field comes from a stated location in public text, or the query location when location evidence was found.
* The cache is in-process memory. Use Redis if you run several workers.
