from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlmodel import Session

from app.database import get_session
from app.models import Project
from app.schemas import (
    InspirationAdoptResponse,
    InspirationPayloadRead,
    InspirationProfileRead,
    InspirationProfileUpdate,
    InspirationReviewRequest,
    InspirationReviewResponse,
    InspirationVolumeGenerateRequest,
    InspirationVolumeGenerateResponse,
    InspirationVolumeGoalCreate,
    InspirationVolumeGoalRead,
    InspirationVolumeGoalUpdate,
)
from app.services import inspiration_service
from app.services.inspiration_service import InspirationError

router = APIRouter()


def _require_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.get("/projects/{project_id}/inspiration", response_model=InspirationPayloadRead)
def get_inspiration(
    project_id: str,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    return inspiration_service.build_inspiration_payload(session, project)


@router.put(
    "/projects/{project_id}/inspiration/profile",
    response_model=InspirationProfileRead,
)
def update_inspiration_profile(
    project_id: str,
    payload: InspirationProfileUpdate,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    return inspiration_service.update_profile(session, project, payload)


@router.post(
    "/projects/{project_id}/inspiration/premise/review",
    response_model=InspirationReviewResponse,
)
async def review_inspiration_premise(
    project_id: str,
    payload: InspirationReviewRequest,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        return await inspiration_service.review_premise(
            session, project, payload.instruction
        )
    except InspirationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post(
    "/projects/{project_id}/inspiration/revisions/{revision_id}/adopt",
    response_model=InspirationAdoptResponse,
)
def adopt_inspiration_revision(
    project_id: str,
    revision_id: str,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        return inspiration_service.adopt_revision(session, project, revision_id)
    except InspirationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post(
    "/projects/{project_id}/inspiration/volume-goals/generate",
    response_model=InspirationVolumeGenerateResponse,
)
async def generate_inspiration_volume_goals(
    project_id: str,
    payload: InspirationVolumeGenerateRequest,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        return await inspiration_service.generate_volume_proposal(
            session,
            project,
            instruction=payload.instruction,
            volume_count=payload.volume_count,
        )
    except InspirationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post(
    "/projects/{project_id}/inspiration/volume-goals/adopt",
    response_model=InspirationPayloadRead,
)
def adopt_inspiration_volume_proposal(
    project_id: str,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        return inspiration_service.adopt_proposal(session, project)
    except InspirationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.delete(
    "/projects/{project_id}/inspiration/volume-goals/proposal",
    response_model=InspirationPayloadRead,
)
def dismiss_inspiration_volume_proposal(
    project_id: str,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        return inspiration_service.dismiss_proposal(session, project)
    except InspirationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post(
    "/projects/{project_id}/inspiration/volume-goals",
    response_model=InspirationVolumeGoalRead,
    status_code=201,
)
def create_inspiration_volume_goal(
    project_id: str,
    payload: InspirationVolumeGoalCreate,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        return inspiration_service.create_volume_goal(session, project, payload)
    except InspirationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.patch(
    "/projects/{project_id}/inspiration/volume-goals/{goal_id}",
    response_model=InspirationVolumeGoalRead,
)
def update_inspiration_volume_goal(
    project_id: str,
    goal_id: str,
    payload: InspirationVolumeGoalUpdate,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        return inspiration_service.update_volume_goal(session, project, goal_id, payload)
    except InspirationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.delete(
    "/projects/{project_id}/inspiration/volume-goals/{goal_id}",
    status_code=204,
)
def delete_inspiration_volume_goal(
    project_id: str,
    goal_id: str,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        inspiration_service.delete_volume_goal(session, project, goal_id)
    except InspirationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return Response(status_code=204)