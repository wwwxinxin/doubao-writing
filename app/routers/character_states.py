from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlmodel import Session

from app.database import get_session
from app.models import CharacterStateEvent, Project
from app.schemas import CharacterStateCreateRequest, CharacterStateUpdateRequest
from app.services import character_state_service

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


@router.get("/projects/{project_id}/character-states")
def get_character_states(
    project_id: str,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    return character_state_service.build_character_state_tracker(session, project_id)


@router.post("/projects/{project_id}/character-states", status_code=201)
def create_character_state(
    project_id: str,
    payload: CharacterStateCreateRequest,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        character_state_service.create_state_event(
            session,
            project_id,
            entry_id=payload.entry_id,
            status=payload.status,
            summary=payload.summary,
            chapter_id=payload.chapter_id,
            chapter_no=payload.chapter_no,
            location=payload.location,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)
    session.commit()
    return character_state_service.build_character_state_tracker(session, project_id)


@router.patch("/character-states/{state_id}")
def update_character_state(
    state_id: str,
    payload: CharacterStateUpdateRequest,
    session: Session = Depends(get_session),
):
    try:
        event = character_state_service.update_state_event(
            session,
            state_id,
            provided=set(payload.model_fields_set),
            chapter_id=payload.chapter_id,
            chapter_no=payload.chapter_no,
            status=payload.status,
            summary=payload.summary,
            location=payload.location,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _touch_project(session, event.project_id)
    session.commit()
    return character_state_service.build_character_state_tracker(session, event.project_id)


@router.delete("/character-states/{state_id}", status_code=204)
def delete_character_state(
    state_id: str,
    session: Session = Depends(get_session),
):
    event = session.get(CharacterStateEvent, state_id)
    if event is None:
        raise HTTPException(status_code=404, detail="角色状态记录不存在")
    project_id = event.project_id
    try:
        character_state_service.delete_state_event(session, state_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    _touch_project(session, project_id)
    session.commit()
    return Response(status_code=204)