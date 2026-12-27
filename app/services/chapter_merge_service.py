from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlmodel import Session, desc, select

from app.models import (
    Chapter,
    ChapterReview,
    ChapterVersion,
    FactEvent,
    Job,
    ModelTrace,
)
from app.services.draft_service import count_words

CONTENT_VERSION_KINDS = {"manual_save", "ai_generated", "ai_fixed", "ai_polished"}


class ChapterMergeError(ValueError):
    pass


def _latest_content_version(session: Session, chapter_id: str) -> ChapterVersion | None:
    return session.exec(
        select(ChapterVersion)
        .where(
            ChapterVersion.chapter_id == chapter_id,
            ChapterVersion.kind.in_(CONTENT_VERSION_KINDS),
            ChapterVersion.content_md.is_not(None),
        )
        .order_by(desc(ChapterVersion.version_no))
    ).first()


def merge_adjacent_chapters(
    session: Session,
    *,
    source_id: str,
    target_id: str,
) -> dict:
    if source_id == target_id:
        raise ChapterMergeError("不能合并到自身")

    source = session.get(Chapter, source_id)
    target = session.get(Chapter, target_id)
    if source is None or target is None:
        raise ChapterMergeError("章节不存在")
    if source.project_id != target.project_id:
        raise ChapterMergeError("只能合并同一项目中的章节")
    if target.chapter_no >= source.chapter_no:
        raise ChapterMergeError("只能把后一章合并到它前面的相邻章节")

    between = session.exec(
        select(Chapter).where(
            Chapter.project_id == target.project_id,
            Chapter.chapter_no > target.chapter_no,
            Chapter.chapter_no < source.chapter_no,
        )
    ).first()
    if between is not None:
        raise ChapterMergeError("只能合并章节列表中的相邻章节")

    target_version = _latest_content_version(session, target.id)
    source_version = _latest_content_version(session, source.id)
    target_body = (target_version.content_md if target_version else "") or ""
    source_body = (source_version.content_md if source_version else "") or ""

    parts = [target_body.strip()]
    if source_body.strip():
        source_title = (source.title or f"第 {source.chapter_no} 章").strip()
        parts.append(f"## {source_title}\n\n{source_body.strip()}")
    merged_content = "\n\n".join(part for part in parts if part).strip()
    if not merged_content:
        raise ChapterMergeError("两个章节都没有可合并的正文")

    latest_target_version = session.exec(
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id == target.id)
        .order_by(desc(ChapterVersion.version_no))
    ).first()
    next_version_no = (latest_target_version.version_no + 1) if latest_target_version else 1
    content_hash = hashlib.sha256(merged_content.encode("utf-8")).hexdigest()

    merged_version = ChapterVersion(
        chapter_id=target.id,
        version_no=next_version_no,
        parent_version_id=latest_target_version.id if latest_target_version else None,
        kind="manual_save",
        label=f"合并章节 v{next_version_no}",
        content_md=merged_content,
        structured_json=json.dumps(
            {
                "generator": "chapter_merge",
                "source_chapter_id": source.id,
                "source_chapter_no": source.chapter_no,
                "source_title": source.title,
                "source_version_id": source_version.id if source_version else None,
            },
            ensure_ascii=False,
        ),
        content_hash=content_hash,
        source="manual",
        created_by="local",
    )
    session.add(merged_version)
    session.flush()

    # 事实/伏笔属于项目级连续性账本，迁移到保留章节；旧版本 ID 不再有效，置空避免悬空引用。
    facts = session.exec(
        select(FactEvent).where(FactEvent.chapter_id == source.id)
    ).all()
    for fact in facts:
        fact.chapter_id = target.id
        fact.chapter_version_id = None
        session.add(fact)

    # 审稿记录绑定被合并章节的具体版本，随源章节一起删除；合并稿可重新审稿。
    reviews = session.exec(
        select(ChapterReview).where(ChapterReview.chapter_id == source.id)
    ).all()
    for review in reviews:
        session.delete(review)

    source_versions = session.exec(
        select(ChapterVersion).where(ChapterVersion.chapter_id == source.id)
    ).all()
    for version in source_versions:
        session.delete(version)

    jobs = session.exec(select(Job).where(Job.chapter_id == source.id)).all()
    for job in jobs:
        job.chapter_id = None
        session.add(job)

    traces = session.exec(
        select(ModelTrace).where(ModelTrace.chapter_id == source.id)
    ).all()
    for trace in traces:
        trace.chapter_id = None
        session.add(trace)

    target.word_count = count_words(merged_content)
    target.current_version_id = merged_version.id
    target.status = "draft_ready"
    target.updated_at = datetime.now(timezone.utc)
    session.add(target)
    session.delete(source)
    session.commit()
    session.refresh(merged_version)
    session.refresh(target)

    return {
        "target_chapter_id": target.id,
        "merged_version_id": merged_version.id,
        "version_no": merged_version.version_no,
        "word_count": target.word_count,
        "source_chapter_id": source_id,
        "source_title": source.title,
    }
