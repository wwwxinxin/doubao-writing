from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, func, select

from app.models import Chapter, ChapterVersion
from app.services.draft_service import count_words

_CHINESE_NUMBER = r"0-9零一二三四五六七八九十百千万两"
_CHAPTER_HEADING_RE = re.compile(
    rf"""
    ^\s{{0,3}}
    (?:\#{{1,6}}\s*)?
    (?:
        第\s*[{_CHINESE_NUMBER}]+\s*[章回节]
        [^\n。！？!?]{{0,80}}
        |
        Chapter\s+\d+[^\n。！？!?]{{0,80}}
        |
        (?:序章|楔子|引子|尾声|终章|番外[^\n。！？!?]{{0,80}})
    )
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)
_MARKDOWN_HEADING_PREFIX_RE = re.compile(r"^\s{0,3}#{1,6}\s*")
_MULTI_BLANK_LINES_RE = re.compile(r"\n{3,}")


def clean_title(line: str) -> str:
    title = _MARKDOWN_HEADING_PREFIX_RE.sub("", line).strip()
    title = re.sub(r"\s+", " ", title)
    return title[:120] or "未命名章节"


def normalize_body(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _MULTI_BLANK_LINES_RE.sub("\n\n", text)
    return text.strip()


def split_manuscript(text: str, fallback_title: str = "导入稿件") -> list[dict[str, str]]:
    """把整本稿件按常见章节标题切分；无法识别标题时作为单章返回。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")

    segments: list[dict[str, str]] = []
    current_title = ""
    current_lines: list[str] = []

    def flush(title: str, body_lines: list[str]) -> None:
        body = normalize_body("\n".join(body_lines))
        if body:
            segments.append({"title": title, "content": body})

    for line in lines:
        if _CHAPTER_HEADING_RE.match(line):
            flush(current_title, current_lines)
            current_title = clean_title(line)
            current_lines = []
        else:
            current_lines.append(line)

    flush(current_title, current_lines)

    if not segments:
        body = normalize_body(text)
        if body:
            segments.append({"title": fallback_title, "content": body})

    # 标题前的大段内容通常是简介/序言；只有少量作者信息时直接丢弃，避免产生空章。
    if segments and not segments[0]["title"]:
        if len(segments) == 1:
            segments[0]["title"] = fallback_title
        elif count_words(segments[0]["content"]) >= 100:
            segments[0]["title"] = "开篇内容"
        else:
            segments.pop(0)

    return segments


def decode_manuscript(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def fallback_title_from_filename(filename: str) -> str:
    title = re.sub(r"\.(md|markdown|txt)$", "", filename or "", flags=re.IGNORECASE).strip()
    title = re.sub(r"[\\/:*?\"<>|]", "_", title)
    return title[:120] or "导入稿件"


def parse_manuscript_file(raw: bytes, filename: str) -> dict[str, Any]:
    if not raw or not raw.strip():
        raise ValueError("稿件文件为空")

    text = decode_manuscript(raw)
    fallback_title = fallback_title_from_filename(filename)
    segments = split_manuscript(text, fallback_title=fallback_title)
    if not segments:
        raise ValueError("未从稿件中解析出有效正文")
    return {
        "fallback_title": fallback_title,
        "segments": segments,
    }


def build_preview(raw: bytes, filename: str, *, excerpt_length: int = 140) -> dict[str, Any]:
    parsed = parse_manuscript_file(raw, filename)
    chapters = []
    total_words = 0

    for order, segment in enumerate(parsed["segments"], start=1):
        content = segment["content"]
        word_count = count_words(content)
        total_words += word_count
        excerpt = re.sub(r"\s+", " ", content).strip()[:excerpt_length]
        chapters.append(
            {
                "order": order,
                "title": segment["title"] or parsed["fallback_title"],
                "word_count": word_count,
                "excerpt": excerpt,
            }
        )

    return {
        "detected_count": len(chapters),
        "total_words": total_words,
        "fallback_title": parsed["fallback_title"],
        "chapters": chapters,
    }


def import_manuscript(
    session: Session,
    *,
    project_id: str,
    raw: bytes,
    filename: str,
) -> dict[str, Any]:
    parsed = parse_manuscript_file(raw, filename)
    fallback_title = parsed["fallback_title"]
    segments = parsed["segments"]

    max_no = session.exec(
        select(func.max(Chapter.chapter_no)).where(Chapter.project_id == project_id)
    ).first()
    next_no = (max_no or 0) + 1
    now = datetime.now(timezone.utc)
    imported: list[dict[str, Any]] = []

    for order, segment in enumerate(segments, start=1):
        content = segment["content"]
        title = segment["title"] or fallback_title
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

        chapter = Chapter(
            project_id=project_id,
            chapter_no=next_no,
            title=title,
            status="draft_ready",
            word_count=count_words(content),
            updated_at=now,
        )
        session.add(chapter)
        session.flush()

        version = ChapterVersion(
            chapter_id=chapter.id,
            version_no=1,
            parent_version_id=None,
            kind="manual_save",
            label="稿件导入 v1",
            content_md=content,
            structured_json=json.dumps(
                {
                    "source": "manuscript_import",
                    "original_filename": filename,
                    "order": order,
                },
                ensure_ascii=False,
            ),
            content_hash=content_hash,
            source="import",
            created_by="local",
        )
        session.add(version)
        session.flush()

        chapter.current_version_id = version.id
        session.add(chapter)

        imported.append(
            {
                "chapter_id": chapter.id,
                "version_id": version.id,
                "chapter_no": chapter.chapter_no,
                "title": title,
                "word_count": chapter.word_count,
            }
        )
        next_no += 1

    session.commit()
    return {
        "imported_count": len(imported),
        "chapters": imported,
    }
