"""FastAPI entry point: serves the website, /api/analyze (resume) and /api/jobs (live search)."""
import asyncio
import contextlib
import logging
import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from .agent_prompt import build_agent_prompt
from .jobs import sources
from .jobs.search import search_jobs
from .llm import provider_configured, provider_name
from .llm_errors import LLMError
from .models import AnalyzeResponse, JobSearchRequest, JobSearchResponse, Preferences
from .profiler import build_profile
from .resume import MAX_BYTES, ResumeError, load_resume
from .search_links import build_links

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
FRONTEND = ROOT / "frontend"
RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_HOUR", "10"))
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("jobscout")


async def _keep_boards_fresh():
    """Keep every employer job board current in the background; searches only read the copy.

    Each pass refreshes only boards whose copy has expired (30 min light / 3 h heavy feeds),
    so after the first pass the work arrives in small batches instead of one big burst.
    """
    while True:
        try:
            t0 = time.time()
            stats = await sources.refresh_boards()
            loaded, total = sources.boards_loaded()
            log.info("board refresh: %s, %d/%d boards loaded, %.0fs", stats, loaded, total, time.time() - t0)
        except Exception:  # never let the refresher die
            log.exception("board refresh failed")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_keep_boards_fresh())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


app = FastAPI(title="AI Job Search Agent", version="0.2.0", lifespan=lifespan)

# Simple in-memory per-IP limiter. Swap for Redis when running more than one server.
_hits: dict[str, deque] = defaultdict(deque)


def _check_rate(request: Request, bucket: str) -> None:
    key = f"{bucket}:{request.client.host if request.client else 'unknown'}"
    now = time.time()
    q = _hits[key]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        raise HTTPException(429, "Too many requests. Please try again later.")
    q.append(now)


@app.get("/api/health")
def health():
    return {"ok": True, "ai_provider": provider_name(), "ai_configured": provider_configured()}


@app.post("/api/analyze", response_model=AnalyzeResponse)
async def analyze(request: Request, resume: UploadFile = File(...), preferences: str = Form("{}")):
    try:
        prefs = Preferences.model_validate_json(preferences)
    except ValidationError as exc:
        raise HTTPException(422, "Invalid questionnaire answers.") from exc

    data = await resume.read(MAX_BYTES + 1)
    try:
        resume_input = load_resume(resume.filename or "", resume.content_type, data)
    except ResumeError as exc:
        raise HTTPException(400, str(exc)) from exc

    _check_rate(request, "analyze")
    try:
        # Sync SDK call: run in a worker thread so other users aren't blocked meanwhile.
        profile = await run_in_threadpool(build_profile, resume_input, prefs)
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc

    # The resume itself is never stored: it lives only in memory for this request.
    return AnalyzeResponse(
        profile=profile,
        search_links=build_links(profile, prefs),
        agent_prompt=build_agent_prompt(profile, prefs),
    )


@app.post("/api/plan", response_model=AnalyzeResponse)
def plan(body: JobSearchRequest):
    """Rebuild search links + agent prompt for a saved profile with new preferences (no AI call)."""
    return AnalyzeResponse(
        profile=body.profile,
        search_links=build_links(body.profile, body.preferences),
        agent_prompt=build_agent_prompt(body.profile, body.preferences),
    )


@app.post("/api/jobs", response_model=JobSearchResponse)
async def jobs(request: Request, body: JobSearchRequest):
    _check_rate(request, "jobs")
    try:
        return await search_jobs(body.profile, body.preferences)
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
