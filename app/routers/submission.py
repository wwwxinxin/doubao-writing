from __future__ import annotations

import re
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlmodel import Session

from app.database import get_session
from app.models import Project
from app.schemas import (
    SubmissionGenerateRequest,
    SubmissionGenerateResponse,
    SubmissionPayloadRead,
    SubmissionProfileUpdate,
)
from app.services import submission_service
from app.services.submission_service import SubmissionError

router = APIRouter()


def _require_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.get(
    "/projects/{project_id}/submission",
    response_model=SubmissionPayloadRead,
)
def get_submission(
    project_id: str,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    return submission_service.build_payload(session, project)


@router.put(
    "/projects/{project_id}/submission/profile",
    response_model=SubmissionPayloadRead,
)
def update_submission_profile(
    project_id: str,
    payload: SubmissionProfileUpdate,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        return submission_service.update_profile(session, project, payload)
    except SubmissionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post(
    "/projects/{project_id}/submission/generate",
    response_model=SubmissionGenerateResponse,
)
async def generate_submission_outline(
    project_id: str,
    payload: SubmissionGenerateRequest | None = None,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    try:
        return await submission_service.generate_outline(
            session, project, payload.instruction if payload else None
        )
    except SubmissionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/projects/{project_id}/submission/export")
def export_submission(
    project_id: str,
    fmt: Literal["txt", "md"] = "txt",
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    payload = submission_service.build_payload(session, project)
    safe_title = re.sub(r'[\\/:*?"<>|\r\n]+', "_", project.title).strip() or "投稿资料"
    filename = f"{safe_title}_投稿资料.{fmt}"
    media_type = "text/markdown; charset=utf-8" if fmt == "md" else "text/plain; charset=utf-8"
    return Response(
        content=payload["rendered_md"],
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        },
    )