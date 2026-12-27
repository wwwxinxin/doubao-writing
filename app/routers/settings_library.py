from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlmodel import Session, select

from app.database import get_session
from app.models import (
    Chapter,
    CharacterStateEvent,
    Project,
    SettingEntry,
    SettingRelationship,
)
from app.schemas import (
    SettingEntryCreate,
    SettingEntryRead,
    SettingEntryUpdate,
    SettingRelationshipCreate,
    SettingRelationshipRead,
    SettingRelationshipUpdate,
)
from app.services import setting_service

router = APIRouter()

ALLOWED_CATEGORIES = set(setting_service.CATEGORY_ORDER)


def _touch_project(session: Session, project: Project) -> None:
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)


def _require_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


def _require_entry(session: Session, entry_id: str) -> SettingEntry:
    entry = session.get(SettingEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="设定条目不存在")
    return entry


def _require_relationship(session: Session, relationship_id: str) -> SettingRelationship:
    relationship = session.get(SettingRelationship, relationship_id)
    if relationship is None:
        raise HTTPException(status_code=404, detail="人物关系不存在")
    return relationship


def _validate_category(category: str) -> str:
    value = (category or "").strip()
    if value not in ALLOWED_CATEGORIES:
        raise HTTPException(
            status_code=400,
            detail="设定分类只能是 character / faction / location / item / world",
        )
    return value


def _validate_name_unique(
    session: Session,
    project_id: str,
    category: str,
    name: str,
    *,
    exclude_id: str | None = None,
) -> None:
    existing = session.exec(
        select(SettingEntry).where(
            SettingEntry.project_id == project_id,
            SettingEntry.category == category,
            SettingEntry.name == name,
        )
    ).all()
    for item in existing:
        if item.id != exclude_id:
            raise HTTPException(
                status_code=409,
                detail=f"「{setting_service.CATEGORY_LABELS.get(category, category)}」分类下已经有同名设定「{name}」",
            )


def _validate_chapter_range(
    first_chapter_no: int | None, last_chapter_no: int | None
) -> None:
    if (
        first_chapter_no is not None
        and last_chapter_no is not None
        and first_chapter_no > last_chapter_no
    ):
        raise HTTPException(status_code=400, detail="首次登场章节不能晚于退场章节")


@router.get("/projects/{project_id}/settings-library")
def get_settings_library(
    project_id: str,
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    return setting_service.build_library_payload(session, project_id)


@router.post(
    "/projects/{project_id}/settings-library/entries",
    response_model=SettingEntryRead,
    status_code=201,
)
def create_setting_entry(
    project_id: str,
    payload: SettingEntryCreate,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    category = _validate_category(payload.category)
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="设定名称不能为空")
    _validate_name_unique(session, project_id, category, name)
    _validate_chapter_range(payload.first_chapter_no, payload.last_chapter_no)
    entry = SettingEntry(
        project_id=project_id,
        category=category,
        name=name,
        role=(payload.role or "").strip() or None,
        status=(payload.status or "active").strip() or "active",
        summary=(payload.summary or "").strip() or None,
        details=(payload.details or "").strip() or None,
        tags_json=setting_service.tags_to_json(payload.tags),
        first_chapter_no=payload.first_chapter_no,
        last_chapter_no=payload.last_chapter_no,
    )
    session.add(entry)
    _touch_project(session, project)
    session.commit()
    session.refresh(entry)
    return setting_service.entry_to_dict(entry)


@router.patch("/settings-library/entries/{entry_id}", response_model=SettingEntryRead)
def update_setting_entry(
    entry_id: str,
    payload: SettingEntryUpdate,
    session: Session = Depends(get_session),
):
    entry = _require_entry(session, entry_id)
    project = session.get(Project, entry.project_id)
    provided = payload.model_fields_set

    old_category = entry.category
    new_category = entry.category
    new_name = entry.name
    if "category" in provided:
        if payload.category is None:
            raise HTTPException(status_code=400, detail="设定分类不能为空")
        new_category = _validate_category(payload.category)
    if "name" in provided:
        if payload.name is None or not payload.name.strip():
            raise HTTPException(status_code=400, detail="设定名称不能为空")
        new_name = payload.name.strip()
    if new_category != entry.category or new_name != entry.name:
        _validate_name_unique(
            session, entry.project_id, new_category, new_name, exclude_id=entry.id
        )

    first_chapter_no = (
        payload.first_chapter_no if "first_chapter_no" in provided else entry.first_chapter_no
    )
    last_chapter_no = (
        payload.last_chapter_no if "last_chapter_no" in provided else entry.last_chapter_no
    )
    _validate_chapter_range(first_chapter_no, last_chapter_no)

    if old_category == "character" and new_category != "character":
        state_events = session.exec(
            select(CharacterStateEvent).where(CharacterStateEvent.entry_id == entry.id)
        ).all()
        for state_event in state_events:
            session.delete(state_event)
    entry.category = new_category
    entry.name = new_name
    if "role" in provided:
        entry.role = (payload.role or "").strip() or None
    if "status" in provided:
        entry.status = (payload.status or "active").strip() or "active"
    if "summary" in provided:
        entry.summary = (payload.summary or "").strip() or None
    if "details" in provided:
        entry.details = (payload.details or "").strip() or None
    if "tags" in provided:
        entry.tags_json = setting_service.tags_to_json(payload.tags or [])
    if "first_chapter_no" in provided:
        entry.first_chapter_no = payload.first_chapter_no
    if "last_chapter_no" in provided:
        entry.last_chapter_no = payload.last_chapter_no
    entry.updated_at = datetime.now(timezone.utc)
    session.add(entry)
    if project is not None:
        _touch_project(session, project)
    session.commit()
    session.refresh(entry)
    relations = setting_service.list_project_relationships(session, entry.project_id)
    relation_count = sum(
        1 for rel in relations if rel.source_id == entry.id or rel.target_id == entry.id
    )
    return setting_service.entry_to_dict(entry, relation_count)


@router.delete("/settings-library/entries/{entry_id}", status_code=204)
def delete_setting_entry(entry_id: str, session: Session = Depends(get_session)):
    entry = _require_entry(session, entry_id)
    project = session.get(Project, entry.project_id)
    relationships = session.exec(
        select(SettingRelationship).where(
            SettingRelationship.project_id == entry.project_id,
            (SettingRelationship.source_id == entry_id)
            | (SettingRelationship.target_id == entry_id),
        )
    ).all()
    for relationship in relationships:
        session.delete(relationship)
    state_events = session.exec(
        select(CharacterStateEvent).where(CharacterStateEvent.entry_id == entry_id)
    ).all()
    for state_event in state_events:
        session.delete(state_event)
    session.delete(entry)
    if project is not None:
        _touch_project(session, project)
    session.commit()
    return Response(status_code=204)


@router.post(
    "/projects/{project_id}/settings-library/relationships",
    response_model=SettingRelationshipRead,
    status_code=201,
)
def create_setting_relationship(
    project_id: str,
    payload: SettingRelationshipCreate,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    if payload.source_id == payload.target_id:
        raise HTTPException(status_code=400, detail="关系的两端不能是同一个设定")
    source = session.get(SettingEntry, payload.source_id)
    target = session.get(SettingEntry, payload.target_id)
    if source is None or target is None:
        raise HTTPException(status_code=400, detail="关系关联的设定条目不存在")
    if source.project_id != project_id or target.project_id != project_id:
        raise HTTPException(status_code=400, detail="关系只能连接同一项目里的设定")
    relation_type = (payload.relation_type or "").strip()
    if not relation_type:
        raise HTTPException(status_code=422, detail="关系类型不能为空")
    relationship = SettingRelationship(
        project_id=project_id,
        source_id=source.id,
        target_id=target.id,
        relation_type=relation_type,
        description=(payload.description or "").strip() or None,
        status=(payload.status or "active").strip() or "active",
    )
    session.add(relationship)
    _touch_project(session, project)
    session.commit()
    session.refresh(relationship)
    return setting_service.relationship_to_dict(
        relationship, {source.id: source, target.id: target}
    )


@router.patch(
    "/settings-library/relationships/{relationship_id}",
    response_model=SettingRelationshipRead,
)
def update_setting_relationship(
    relationship_id: str,
    payload: SettingRelationshipUpdate,
    session: Session = Depends(get_session),
):
    relationship = _require_relationship(session, relationship_id)
    project = session.get(Project, relationship.project_id)
    provided = payload.model_fields_set

    source_id = payload.source_id if "source_id" in provided and payload.source_id else relationship.source_id
    target_id = payload.target_id if "target_id" in provided and payload.target_id else relationship.target_id
    if source_id == target_id:
        raise HTTPException(status_code=400, detail="关系的两端不能是同一个设定")
    source = session.get(SettingEntry, source_id)
    target = session.get(SettingEntry, target_id)
    if source is None or target is None:
        raise HTTPException(status_code=400, detail="关系关联的设定条目不存在")
    if source.project_id != relationship.project_id or target.project_id != relationship.project_id:
        raise HTTPException(status_code=400, detail="关系只能连接同一项目里的设定")

    relationship.source_id = source.id
    relationship.target_id = target.id
    if "relation_type" in provided:
        relation_type = (payload.relation_type or "").strip()
        if not relation_type:
            raise HTTPException(status_code=400, detail="关系类型不能为空")
        relationship.relation_type = relation_type
    if "description" in provided:
        relationship.description = (payload.description or "").strip() or None
    if "status" in provided:
        relationship.status = (payload.status or "active").strip() or "active"
    relationship.updated_at = datetime.now(timezone.utc)
    session.add(relationship)
    if project is not None:
        _touch_project(session, project)
    session.commit()
    session.refresh(relationship)
    return setting_service.relationship_to_dict(
        relationship, {source.id: source, target.id: target}
    )


@router.delete("/settings-library/relationships/{relationship_id}", status_code=204)
def delete_setting_relationship(
    relationship_id: str, session: Session = Depends(get_session)
):
    relationship = _require_relationship(session, relationship_id)
    project = session.get(Project, relationship.project_id)
    session.delete(relationship)
    if project is not None:
        _touch_project(session, project)
    session.commit()
    return Response(status_code=204)


@router.get("/projects/{project_id}/settings-library/context-preview")
def preview_settings_context(
    project_id: str,
    chapter_id: str | None = Query(default=None),
    max_chars: int = Query(default=2400, ge=300, le=8000),
    session: Session = Depends(get_session),
):
    _require_project(session, project_id)
    chapter: Chapter | None = None
    if chapter_id:
        chapter = session.get(Chapter, chapter_id)
        if chapter is None or chapter.project_id != project_id:
            raise HTTPException(status_code=404, detail="章节不存在")
    return setting_service.build_context_preview(
        session, project_id, chapter, max_chars=max_chars
    )