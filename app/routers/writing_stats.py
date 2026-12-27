from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from app.database import get_session
from app.models import Project
from app.schemas import WritingGoalRead, WritingGoalUpdate, WritingStatsRead
from app.services import writing_stats_service

router = APIRouter()


def _require_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.get("/projects/{project_id}/writing-stats", response_model=WritingStatsRead)
def get_writing_stats(
    project_id: str,
    days: int = Query(default=writing_stats_service.DEFAULT_STATS_DAYS, ge=7, le=90),
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    return writing_stats_service.build_writing_stats(session, project_id, days=days)


@router.put("/projects/{project_id}/writing-goal", response_model=WritingGoalRead)
def update_writing_goal(
    project_id: str,
    payload: WritingGoalUpdate,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    goal = writing_stats_service.set_daily_word_goal(
        session,
        project_id,
        payload.daily_word_goal,
    )
    return WritingGoalRead(
        project_id=project_id,
        daily_word_goal=goal.daily_word_goal,
        updated_at=goal.updated_at,
    )