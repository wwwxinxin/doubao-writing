from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from sqlmodel import Session, desc, select

from app.agents.draft_agent import DRAFT_PROMPT_VERSION
from app.agents.review_agent import FIX_PROMPT_VERSION
from app.models import Chapter, ChapterVersion

_CJK_CHAR_RE = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3001-\u303f\uff01-\uff5e]"
)
_LATIN_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")


def count_words(text: str) -> int:
    """统计中文汉字/标点与英文数字单词数，避免整段中文被算成一个词。"""
    text = text or ""
    return len(_CJK_CHAR_RE.findall(text)) + len(_LATIN_WORD_RE.findall(text))


def save_generated_content(
    session: Session,
    chapter: Chapter,
    content: str,
    *,
    kind: str,
    label_prefix: str,
    generator: str,
    prompt_version: str,
    model_name: str | None,
    metadata: dict | None = None,
) -> ChapterVersion:
    content = content.strip()
    if not content:
        raise ValueError("模型未生成有效正文")

    latest = session.exec(
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id == chapter.id)
        .order_by(desc(ChapterVersion.version_no))
    ).first()
    version_no = (latest.version_no + 1) if latest else 1
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

    structured = {"generator": generator}
    if metadata:
        structured.update(metadata)

    version = ChapterVersion(
        chapter_id=chapter.id,
        version_no=version_no,
        parent_version_id=latest.id if latest else None,
        kind=kind,
        label=f"{label_prefix} v{version_no}",
        content_md=content,
        structured_json=json.dumps(structured, ensure_ascii=False),
        content_hash=content_hash,
        source="ai",
        prompt_version=prompt_version,
        model_name=model_name,
        created_by="local",
    )
    session.add(version)

    chapter.word_count = count_words(content)
    chapter.current_version_id = version.id
    chapter.status = "draft_ready"
    chapter.updated_at = datetime.now(timezone.utc)
    session.add(chapter)

    session.commit()
    session.refresh(version)
    session.refresh(chapter)
    return version


def save_ai_draft(
    session: Session,
    chapter: Chapter,
    content: str,
    *,
    model_name: str | None,
    blueprint_version_id: str | None = None,
    continuation_job_id: str | None = None,
    prefix_length: int | None = None,
) -> ChapterVersion:
    metadata: dict[str, object] = {"blueprint_version_id": blueprint_version_id}
    if continuation_job_id:
        metadata["continuation_job_id"] = continuation_job_id
        metadata["continuation_prefix_length"] = prefix_length or 0
    return save_generated_content(
        session,
        chapter,
        content,
        kind="ai_generated",
        label_prefix="AI 正文",
        generator="draft_agent_continue" if continuation_job_id else "draft_agent",
        prompt_version=DRAFT_PROMPT_VERSION,
        model_name=model_name,
        metadata=metadata,
    )


def save_ai_fix(
    session: Session,
    chapter: Chapter,
    content: str,
    *,
    model_name: str | None,
    review_id: str,
    blueprint_version_id: str | None = None,
) -> ChapterVersion:
    return save_generated_content(
        session,
        chapter,
        content,
        kind="ai_fixed",
        label_prefix="AI 修复稿",
        generator="fix_agent",
        prompt_version=FIX_PROMPT_VERSION,
        model_name=model_name,
        metadata={
            "review_id": review_id,
            "blueprint_version_id": blueprint_version_id,
        },
    )
