from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app.database import get_session
from app.models import Project
from app.schemas import ConsistencyIssueRequest
from app.services import consistency_service

router = APIRouter()


def _require_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


def _touch_project(session: Session, project_id: str) -> None:
    project = session.get(Project, project_id)
    if project is not None:
        project.updated_at = datetime.now(timezone.utc)
        session.add(project)


@router.get("/projects/{project_id}/consistency")
def get_consistency(
    project_id: str,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    return consistency_service.build_consistency_tracker(session, project_id)


@router.post("/projects/{project_id}/consistency/dismiss")
def dismiss_consistency_issue(
    project_id: str,
    payload: ConsistencyIssueRequest,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    tracker = consistency_service.build_consistency_tracker(session, project_id)
    issue = next((item for item in tracker["issues"] if item["key"] == payload.issue_key), None)
    if issue is None:
        raise HTTPException(status_code=400, detail="这条提醒已不存在，请重新检查后再试")
    try:
        consistency_service.dismiss_issue(session, project_id, payload.issue_key, payload.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _touch_project(session, project_id)
    session.commit()
    return consistency_service.build_consistency_tracker(session, project_id)


@router.post("/projects/{project_id}/consistency/restore")
def restore_consistency_issue(
    project_id: str,
    payload: ConsistencyIssueRequest,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    tracker = consistency_service.build_consistency_tracker(session, project_id)
    issue = next((item for item in tracker["issues"] if item["key"] == payload.issue_key), None)
    if issue is None:
        raise HTTPException(status_code=400, detail="这条提醒已不存在，请重新检查后再试")
    try:
        consistency_service.restore_issue(session, project_id, payload.issue_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _touch_project(session, project_id)
    session.commit()
    return consistency_service.build_consistency_tracker(session, project_id)