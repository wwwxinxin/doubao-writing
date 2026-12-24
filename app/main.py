from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from app.config import settings
from app.database import engine, init_db
from app.routers import chapters, facts, jobs, model, outlines, projects
from app.services import job_service

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with Session(engine) as session:
        job_service.mark_interrupted_jobs(session)
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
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
app.include_router(chapters.router, prefix="/api/chapters", tags=["chapters"])
app.include_router(facts.router, prefix="/api", tags=["facts"])
app.include_router(outlines.router, prefix="/api/outlines", tags=["outlines"])
app.include_router(jobs.router, prefix="/api/jobs", tags=["jobs"])
app.include_router(model.router, prefix="/api/model", tags=["model"])


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": "0.1.0",
    }


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
