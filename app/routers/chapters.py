from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, desc, func, select

from app.database import get_session
from app.models import Chapter, ChapterVersion, Job
from app.schemas import (
    BlueprintRead,
    BlueprintSaveRequest,
    ChapterContentRead,
    ChapterCreate,
    ChapterRead,
    ChapterVersionRead,
    ContentSave,
    JobRead,
)
from app.services import blueprint_service, job_service

router = APIRouter()


def count_words(text: str) -> int:
    """中文按非空白字符计数，英文单词也能得到近似结果。"""
    if not text:
        return 0
    return len(re.sub(r"\s+", "", text))


@router.get("/project/{project_id}", response_model=list[ChapterRead])
def list_chapters(project_id: str, session: Session = Depends(get_session)):
    statement = (
        select(Chapter)
        .where(Chapter.project_id == project_id)
        .order_by(Chapter.chapter_no.asc())
    )
    return session.exec(statement).all()


@router.post("/project/{project_id}", response_model=ChapterRead, status_code=201)
def create_chapter(
    project_id: str,
    payload: ChapterCreate,
    session: Session = Depends(get_session),
):
    chapter_no = payload.chapter_no
    if chapter_no is None:
        max_no = session.exec(
            select(func.max(Chapter.chapter_no)).where(
                Chapter.project_id == project_id
            )
        ).first()
        chapter_no = (max_no or 0) + 1

    chapter = Chapter(
        project_id=project_id,
        chapter_no=chapter_no,
        title=payload.title or f"第 {chapter_no} 章",
    )
    session.add(chapter)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="章节号已存在")
    session.refresh(chapter)
    return chapter


@router.get("/{chapter_id}", response_model=ChapterRead)
def get_chapter(chapter_id: str, session: Session = Depends(get_session)):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    return chapter


@router.get("/{chapter_id}/content", response_model=ChapterContentRead)
def get_chapter_content(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    version = None
    if chapter.current_version_id:
        version = session.get(ChapterVersion, chapter.current_version_id)

    if version is None:
        version = session.exec(
            select(ChapterVersion)
            .where(ChapterVersion.chapter_id == chapter_id)
            .order_by(desc(ChapterVersion.version_no))
        ).first()

    return ChapterContentRead(
        chapter_id=chapter.id,
        content_md=version.content_md if version else "",
        version_id=version.id if version else None,
        version_no=version.version_no if version else None,
        word_count=chapter.word_count,
    )


@router.put("/{chapter_id}/content", response_model=ChapterVersionRead)
def save_chapter_content(
    chapter_id: str,
    payload: ContentSave,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    if chapter.locked:
        raise HTTPException(status_code=409, detail="章节已锁定，不能直接覆盖")

    latest = session.exec(
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id == chapter_id)
        .order_by(desc(ChapterVersion.version_no))
    ).first()
    version_no = (latest.version_no + 1) if latest else 1

    content_hash = hashlib.sha256(payload.content_md.encode("utf-8")).hexdigest()
    version = ChapterVersion(
        chapter_id=chapter_id,
        version_no=version_no,
        parent_version_id=latest.id if latest else None,
        kind="manual_save",
        label=payload.label or f"手动保存 v{version_no}",
        content_md=payload.content_md,
        content_hash=content_hash,
        source="manual",
        created_by="local",
    )

    chapter.word_count = count_words(payload.content_md)
    chapter.current_version_id = version.id
    chapter.updated_at = datetime.now(timezone.utc)
    if chapter.status in {
        "planned",
        "blueprint_generating",
        "blueprint_waiting_user",
        "ready_for_draft",
    }:
        chapter.status = "draft_ready"

    session.add(version)
    session.add(chapter)
    session.commit()
    session.refresh(version)
    return version


def _latest_blueprint_version(session: Session, chapter_id: str) -> ChapterVersion | None:
    return session.exec(
        select(ChapterVersion)
        .where(
            ChapterVersion.chapter_id == chapter_id,
            ChapterVersion.kind == "blueprint",
        )
        .order_by(desc(ChapterVersion.version_no))
    ).first()


def _blueprint_read(chapter: Chapter, version: ChapterVersion | None) -> BlueprintRead:
    try:
        blueprint = json.loads(chapter.blueprint_json or "{}")
    except json.JSONDecodeError:
        blueprint = {}

    if not blueprint and version is not None:
        try:
            blueprint = json.loads(version.structured_json or "{}")
        except json.JSONDecodeError:
            blueprint = {}

    return BlueprintRead(
        chapter_id=chapter.id,
        blueprint=blueprint if isinstance(blueprint, dict) else {},
        blueprint_status=chapter.blueprint_status,
        version_id=version.id if version else None,
        version_no=version.version_no if version else None,
    )


@router.get("/{chapter_id}/blueprint", response_model=BlueprintRead)
def get_chapter_blueprint(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    return _blueprint_read(chapter, _latest_blueprint_version(session, chapter_id))


@router.post(
    "/{chapter_id}/blueprint/generate",
    response_model=JobRead,
    status_code=202,
)
def generate_chapter_blueprint(
    chapter_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    active_job = job_service.get_active_chapter_job(session, chapter_id, "blueprint_generate")
    if active_job is not None:
        return active_job

    l1 = blueprint_service.get_approved_outline(session, chapter.project_id, "L1")
    l2 = blueprint_service.get_approved_outline(session, chapter.project_id, "L2")
    if l1 is None or l2 is None:
        raise HTTPException(status_code=409, detail="请先批准 L1 总纲和 L2 卷纲")

    job = job_service.create_job(
        session,
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        job_type="blueprint_generate",
        input_data={"chapter_no": chapter.chapter_no},
    )

    chapter.blueprint_status = "generating"
    if not chapter.current_version_id and chapter.status in {
        "planned",
        "blueprint_waiting_user",
        "ready_for_draft",
    }:
        chapter.status = "blueprint_generating"
    chapter.updated_at = datetime.now(timezone.utc)
    session.add(chapter)
    session.commit()

    background_tasks.add_task(blueprint_service.run_blueprint_job, job.id)
    return job


@router.put("/{chapter_id}/blueprint", response_model=BlueprintRead)
def save_chapter_blueprint(
    chapter_id: str,
    payload: BlueprintSaveRequest,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    if chapter.blueprint_status == "approved":
        raise HTTPException(status_code=409, detail="蓝图已批准锁定；如需修改请重新生成")

    try:
        version = blueprint_service.save_blueprint_version(
            session,
            chapter,
            payload.blueprint,
            source="manual",
        )
    except blueprint_service.BlueprintValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _blueprint_read(chapter, version)


@router.post("/{chapter_id}/blueprint/approve", response_model=BlueprintRead)
def approve_chapter_blueprint(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    version = _latest_blueprint_version(session, chapter_id)
    blueprint = _blueprint_read(chapter, version).blueprint
    if not blueprint:
        raise HTTPException(status_code=400, detail="蓝图内容为空，不能批准")

    chapter.blueprint_status = "approved"
    if not chapter.current_version_id and chapter.status in {
        "planned",
        "blueprint_generating",
        "blueprint_waiting_user",
    }:
        chapter.status = "ready_for_draft"
    chapter.updated_at = datetime.now(timezone.utc)
    session.add(chapter)
    session.commit()
    session.refresh(chapter)

    return _blueprint_read(chapter, version)


@router.get("/{chapter_id}/versions", response_model=list[ChapterVersionRead])
def list_versions(chapter_id: str, session: Session = Depends(get_session)):
    statement = (
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id == chapter_id)
        .order_by(desc(ChapterVersion.version_no))
    )
    return session.exec(statement).all()
