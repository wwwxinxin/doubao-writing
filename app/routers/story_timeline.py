from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from app.database import get_session
from app.models import Project
from app.services import story_timeline_service

router = APIRouter()


@router.get("/projects/{project_id}/story-timeline")
def get_story_timeline(
    project_id: str,
    type: str = Query(default="all", pattern="^(all|character|foreshadow|relationship)$"),
    q: str = Query(default="", max_length=120),
    chapter_from: int | None = Query(default=None, ge=1),
    chapter_to: int | None = Query(default=None, ge=1),
    include_proposed: bool = Query(default=False),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    if chapter_from is not None and chapter_to is not None and chapter_from > chapter_to:
        raise HTTPException(status_code=422, detail="起始章节不能大于结束章节")
    return story_timeline_service.build_story_timeline(
        session,
        project_id,
        event_type=type,
        query=q,
        chapter_from=chapter_from,
        chapter_to=chapter_to,
        include_proposed=include_proposed,
        offset=offset,
        limit=limit,
    )