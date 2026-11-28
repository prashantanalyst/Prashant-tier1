import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import load_settings
from app.schemas import ProspectRequest
from app.services.llm_service import LLMService
from app.services.profile_extractor import ProfileExtractor
from app.services.prospect_service import AllPlatformsFailed, InvalidQuery, NoSearchProvider, ProspectService
from app.services.query_service import QueryService
from app.services.relevance_service import RelevanceService
from app.services.search_service import build_search_service
from app.utils.cache import TTLCache

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def build_service(settings, client: httpx.AsyncClient) -> ProspectService:
    cache = TTLCache(settings.cache_ttl)
    llm = LLMService(settings, client)
    search = build_search_service(settings, client, cache)
    return ProspectService(
        settings, client, QueryService(llm, cache), search,
        ProfileExtractor(client, settings.request_timeout, settings.max_pages_to_fetch),
        RelevanceService(llm, settings.min_relevance), cache,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    async with httpx.AsyncClient(limits=httpx.Limits(max_connections=40)) as client:
        if not getattr(app.state, "service", None):
            app.state.service = build_service(settings, client)
        yield


app = FastAPI(title="AI Prospect Discovery API", version="1.0.0", lifespan=lifespan,
              description="Natural-language prospect discovery across Google, LinkedIn, X, YouTube, Instagram, WhatsApp, Facebook, Email and Threads.")


def _err(status: int, msg: str, **extra):
    return JSONResponse(status_code=status, content={"success": False, "error": msg, **extra})


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError):
    return _err(422, "Invalid request body. Send JSON like {\"query\": \"Football lovers in Washington DC in USA\"}.")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/prospect-discovery")
async def prospect_discovery(req: ProspectRequest, request: Request, debug: bool = Query(False, description="Include pipeline diagnostics")):
    svc: ProspectService = request.app.state.service
    try:
        return await svc.discover(req.query, debug=debug)
    except InvalidQuery as e:
        return _err(422, str(e))
    except NoSearchProvider as e:
        return _err(503, str(e))
    except AllPlatformsFailed as e:
        return _err(502, "All discovery platforms failed. Check API keys and quotas.", platform_status=e.status)
    except Exception:
        logging.getLogger("api").exception("unhandled error")
        return _err(500, "Unexpected server error.")
