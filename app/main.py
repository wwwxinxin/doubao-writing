from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from app.config import RESOURCE_DIR, settings
from app.database import engine, init_db
from app.routers import (
    chapters,
    character_states,
    consistency,
    facts,
    generation_settings,
    inspiration,
    jobs,
    materials,
    model,
    outlines,
    projects,
    prompts,
    settings_library,
    story_timeline,
    structure,
    submission,
    traces,
    writing_stats,
)
from app.services import job_service, prompt_registry_service
from app.services.job_watchdog import run_job_watchdog

FRONTEND_DIR = RESOURCE_DIR / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with Session(engine) as session:
        job_service.mark_interrupted_jobs(session)
        job_service.recover_interrupted_blueprint_chapters(session)
        prompt_registry_service.ensure_prompt_snapshots(session)
    watchdog_task = asyncio.create_task(run_job_watchdog())
    try:
        yield
    finally:
        watchdog_task.cancel()
        try:
            await watchdog_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title=settings.app_name,
    version="0.3.2",
    description="AI Agent 小说写作本地桌面版",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(127\.0\.0\.1|localhost):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
app.include_router(structure.router, prefix="/api", tags=["structure"])
app.include_router(inspiration.router, prefix="/api", tags=["inspiration"])
app.include_router(materials.router, prefix="/api", tags=["materials"])
app.include_router(submission.router, prefix="/api", tags=["submission"])
app.include_router(settings_library.router, prefix="/api", tags=["settings-library"])
app.include_router(character_states.router, prefix="/api", tags=["character-states"])
app.include_router(consistency.router, prefix="/api", tags=["consistency"])
app.include_router(writing_stats.router, prefix="/api", tags=["writing-stats"])
app.include_router(chapters.router, prefix="/api/chapters", tags=["chapters"])
app.include_router(facts.router, prefix="/api", tags=["facts"])
app.include_router(outlines.router, prefix="/api/outlines", tags=["outlines"])
app.include_router(jobs.router, prefix="/api/jobs", tags=["jobs"])
app.include_router(model.router, prefix="/api/model", tags=["model"])
app.include_router(generation_settings.router, prefix="/api/generation-settings", tags=["generation-settings"])
app.include_router(prompts.router, prefix="/api/prompts", tags=["prompts"])
app.include_router(traces.router, prefix="/api", tags=["traces"])
app.include_router(story_timeline.router, prefix="/api", tags=["story-timeline"])


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": "0.3.2",
    }


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
