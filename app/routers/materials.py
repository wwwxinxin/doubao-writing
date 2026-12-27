from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.database import get_session
from app.models import Project
from app.schemas import (
    MaterialItemCreate,
    MaterialItemRead,
    MaterialItemUpdate,
    MaterialLibraryRead,
)
from app.services import materials_service
from app.services.materials_service import MaterialError

router = APIRouter()


def _require_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.get(
    "/projects/{project_id}/materials",
    response_model=MaterialLibraryRead,
)
def get_materials(
    project_id: str,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    return materials_service.build_library(session, project_id)


class MaterialPreviewPayload(BaseModel):
    title: str = Field(default="", max_length=160)
    content: str = Field(min_length=1, max_length=30000)
    note: str = Field(default="", max_length=1000)
    stage: str = Field(default="draft", max_length=32)
    chapter_id: str | None = None


@router.post("/projects/{project_id}/materials/preview")
def preview_material_template(
    project_id: str,
    payload: MaterialPreviewPayload,
    session: Session = Depends(get_session),
):
    """预览素材模板变量替换效果（按当前项目/指定章节）。"""
    _require_project(session, project_id)
    try:
        return materials_service.preview_template(
            session,
            project_id,
            content=payload.content,
            title=payload.title,
            note=payload.note,
            stage=payload.stage,
            chapter_id=payload.chapter_id,
        )
    except MaterialError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post(
    "/projects/{project_id}/materials",
    response_model=MaterialItemRead,
    status_code=201,
)
def create_material(
    project_id: str,
    payload: MaterialItemCreate,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    try:
        return materials_service.create_item(session, project_id, payload)
    except MaterialError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.patch(
    "/projects/{project_id}/materials/{item_id}",
    response_model=MaterialItemRead,
)
def update_material(
    project_id: str,
    item_id: str,
    payload: MaterialItemUpdate,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    try:
        return materials_service.update_item(session, project_id, item_id, payload)
    except MaterialError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.delete(
    "/projects/{project_id}/materials/{item_id}",
    status_code=204,
)
def delete_material(
    project_id: str,
    item_id: str,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    try:
        materials_service.delete_item(session, project_id, item_id)
    except MaterialError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return Response(status_code=204)


@router.post(
    "/projects/{project_id}/materials/{item_id}/activate",
    response_model=MaterialLibraryRead,
)
def activate_material(
    project_id: str,
    item_id: str,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    try:
        return materials_service.activate_item(session, project_id, item_id)
    except MaterialError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post(
    "/projects/{project_id}/materials/{item_id}/deactivate",
    response_model=MaterialLibraryRead,
)
def deactivate_material(
    project_id: str,
    item_id: str,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    try:
        return materials_service.deactivate_item(session, project_id, item_id)
    except MaterialError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc