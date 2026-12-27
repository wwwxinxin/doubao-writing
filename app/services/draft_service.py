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
_CONTINUATION_OVERLAP_MIN_CHARS = 12
_CONTINUATION_OVERLAP_MAX_CHARS = 4000
_PARAGRAPH_END_CHARS = set("。！？!?…”’」』）)】")


def count_words(text: str) -> int:
    """统计中文汉字/标点与英文数字单词数，避免整段中文被算成一个词。"""
    text = text or ""
    return len(_CJK_CHAR_RE.findall(text)) + len(_LATIN_WORD_RE.findall(text))


def _continuation_overlap_size(left: str, right: str) -> int:
    """返回 left 后缀与 right 前缀的最长精确重叠长度。"""
    max_size = min(
        len(left),
        len(right),
        _CONTINUATION_OVERLAP_MAX_CHARS,
    )
    for size in range(max_size, _CONTINUATION_OVERLAP_MIN_CHARS - 1, -1):
        if left.endswith(right[:size]):
            return size
    return 0


def build_continuation_content(prefix: str, generated: str) -> tuple[str, str]:
    """拼接中断前缀和续写输出，去掉模型重复输出的前缀尾部。

    返回 (完整正文, 实际新增片段)。新增片段可能为空，由调用方决定是否报错。
    """
    raw_left = prefix or ""
    left = raw_left.rstrip()
    right = (generated or "").strip()

    if not left:
        return right, right
    if not right:
        return left, ""

    overlap = _continuation_overlap_size(left, right)
    if overlap:
        right = right[overlap:].strip()

    if not right:
        return left, ""

    had_trailing_break = len(raw_left) != len(raw_left.rstrip())
    starts_new_paragraph = had_trailing_break or left[-1] in _PARAGRAPH_END_CHARS
    separator = "\n\n" if starts_new_paragraph else ""
    return f"{left}{separator}{right}", right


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
    prompt_version: str = FIX_PROMPT_VERSION,
    fix_mode: str | None = None,
    continuation_job_id: str | None = None,
    continuation_job_type: str | None = None,
    prefix_length: int | None = None,
) -> ChapterVersion:
    metadata: dict[str, object] = {
        "review_id": review_id,
        "blueprint_version_id": blueprint_version_id,
    }
    if fix_mode:
        metadata["fix_mode"] = fix_mode
    generator = "fix_agent"
    if continuation_job_id:
        generator = "fix_agent_continue"
        metadata["continuation_job_id"] = continuation_job_id
        metadata["continuation_prefix_length"] = prefix_length or 0
        if continuation_job_type:
            metadata["continuation_job_type"] = continuation_job_type
    return save_generated_content(
        session,
        chapter,
        content,
        kind="ai_fixed",
        label_prefix="AI 修复稿",
        generator=generator,
        prompt_version=prompt_version,
        model_name=model_name,
        metadata=metadata,
    )
