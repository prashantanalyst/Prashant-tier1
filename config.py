import os
from dataclasses import dataclass


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    serper_api_key: str
    brave_api_key: str
    youtube_api_key: str
    llm_provider: str
    llm_model: str
    anthropic_api_key: str
    gemini_api_key: str
    openai_api_key: str
    request_timeout: float
    platform_timeout: float
    max_results_per_platform: int
    max_pages_to_fetch: int
    cache_ttl: int
    min_relevance: float


def load_settings() -> Settings:
    return Settings(
        serper_api_key=os.getenv("SERPER_API_KEY", ""),
        brave_api_key=os.getenv("BRAVE_API_KEY", ""),
        youtube_api_key=os.getenv("YOUTUBE_API_KEY", ""),
        llm_provider=os.getenv("LLM_PROVIDER", "none").lower(),
        llm_model=os.getenv("LLM_MODEL", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        request_timeout=_f("REQUEST_TIMEOUT_SECONDS", 12),
        platform_timeout=_f("PLATFORM_TIMEOUT_SECONDS", 25),
        max_results_per_platform=int(_f("MAX_RESULTS_PER_PLATFORM", 10)),
        max_pages_to_fetch=int(_f("MAX_PAGES_TO_FETCH", 8)),
        cache_ttl=int(_f("CACHE_TTL_SECONDS", 3600)),
        min_relevance=_f("MIN_RELEVANCE_SCORE", 0.45),
    )
