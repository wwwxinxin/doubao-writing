from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from sqlmodel import Session, desc, select

from app.agents.draft_agent import DRAFT_PROMPT_VERSION
from app.models import Chapter, ChapterVersion

_NON_WHITESPACE_RE = re.compile(r"\S+")


def count_words(text: str) -> int:
    return len(_NON_WHITESPACE_RE.findall(text or ""))


def save_ai_draft(
    session: Session,
    chapter: Chapter,
    content: str,
    *,
    model_name: str | None,
    blueprint_version_id: str | None = None,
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

    version = ChapterVersion(
        chapter_id=chapter.id,
        version_no=version_no,
        parent_version_id=latest.id if latest else None,
        kind="ai_generated",
        label=f"AI 正文 v{version_no}",
        content_md=content,
        structured_json=json.dumps(
            {
                "generator": "draft_agent",
                "blueprint_version_id": blueprint_version_id,
            },
            ensure_ascii=False,
        ),
        content_hash=content_hash,
        source="ai",
        prompt_version=DRAFT_PROMPT_VERSION,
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
