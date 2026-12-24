from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, desc, func, select

from app.database import get_session
from app.models import Chapter, ChapterVersion
from app.schemas import (
    ChapterContentRead,
    ChapterCreate,
    ChapterRead,
    ChapterVersionRead,
    ContentSave,
)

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
    if chapter.status == "planned":
        chapter.status = "draft_ready"

    session.add(version)
    session.add(chapter)
    session.commit()
    session.refresh(version)
    return version


@router.get("/{chapter_id}/versions", response_model=list[ChapterVersionRead])
def list_versions(chapter_id: str, session: Session = Depends(get_session)):
    statement = (
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id == chapter_id)
        .order_by(desc(ChapterVersion.version_no))
    )
    return session.exec(statement).all()
