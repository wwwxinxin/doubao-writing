from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from app.models import (
    Chapter,
    ChapterReview,
    ChapterVersion,
    FactEvent,
    Job,
    JobEvent,
    ModelTrace,
    Outline,
    Project,
)
from app.services.review_service import (
    CONTENT_VERSION_KINDS,
    get_latest_content_version,
)

EXPORT_FORMAT = "doubao_writing_full_backup"
EXPORT_VERSION = 1


def _jsonable_rows(rows: list[Any]) -> list[dict[str, Any]]:
    return [row.model_dump(mode="json") for row in rows]


def _latest_outlines(session: Session, project_id: str) -> list[Outline]:
    outlines = session.exec(
        select(Outline)
        .where(Outline.project_id == project_id)
        .order_by(Outline.level.asc(), Outline.version_no.desc(), Outline.created_at.desc())
    ).all()

    latest: dict[str, Outline] = {}
    for outline in outlines:
        # 排序后每个 level 的第一条就是最新版本。
        latest.setdefault(outline.level, outline)
    return [latest[level] for level in sorted(latest)]


def _chapter_content(session: Session, chapter: Chapter) -> tuple[str, ChapterVersion | None]:
    if chapter.current_version_id:
        version = session.get(ChapterVersion, chapter.current_version_id)
        if (
            version is not None
            and version.chapter_id == chapter.id
            and version.kind in CONTENT_VERSION_KINDS
            and (version.content_md or "").strip()
        ):
            return version.content_md, version

    version = get_latest_content_version(session, chapter.id)
    if version is not None and (version.content_md or "").strip():
        return version.content_md, version
    return "", None


def build_full_export(session: Session, project: Project) -> dict[str, Any]:
    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project.id)
        .order_by(Chapter.chapter_no.asc())
    ).all()
    chapter_ids = [chapter.id for chapter in chapters]

    outlines = session.exec(
        select(Outline)
        .where(Outline.project_id == project.id)
        .order_by(Outline.level.asc(), Outline.version_no.asc())
    ).all()
    versions = session.exec(
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id.in_(chapter_ids))
        .order_by(ChapterVersion.chapter_id.asc(), ChapterVersion.version_no.asc())
    ).all() if chapter_ids else []
    reviews = session.exec(
        select(ChapterReview)
        .where(ChapterReview.project_id == project.id)
        .order_by(ChapterReview.chapter_id.asc(), ChapterReview.round_no.asc())
    ).all()
    facts = session.exec(
        select(FactEvent)
        .where(FactEvent.project_id == project.id)
        .order_by(FactEvent.created_at.asc())
    ).all()
    jobs = session.exec(
        select(Job)
        .where(Job.project_id == project.id)
        .order_by(Job.created_at.asc())
    ).all()
    job_events = session.exec(
        select(JobEvent)
        .where(JobEvent.project_id == project.id)
        .order_by(JobEvent.job_id.asc(), JobEvent.sequence.asc())
    ).all()
    traces = session.exec(
        select(ModelTrace)
        .where(ModelTrace.project_id == project.id)
        .order_by(ModelTrace.created_at.asc())
    ).all()

    return {
        "export_format": EXPORT_FORMAT,
        "export_version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "project": project.model_dump(mode="json"),
        "outlines": _jsonable_rows(outlines),
        "chapters": _jsonable_rows(chapters),
        "chapter_versions": _jsonable_rows(versions),
        "chapter_reviews": _jsonable_rows(reviews),
        "fact_events": _jsonable_rows(facts),
        "jobs": _jsonable_rows(jobs),
        "job_events": _jsonable_rows(job_events),
        "model_traces": _jsonable_rows(traces),
    }


def build_markdown_export(session: Session, project: Project) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines: list[str] = [
        f"# {project.title}",
        "",
        f"> 由豆包写作导出 · {now}",
        "",
    ]

    meta_items = [
        ("题材", project.genre),
        ("子题材", project.sub_genre),
        ("目标字数", project.target_words),
        ("当前阶段", project.current_stage),
        ("一句话简介", project.logline),
        ("风格指南", project.style_guide),
    ]
    if any(value not in {None, ""} for _, value in meta_items):
        lines.extend(["## 作品信息", ""])
        for label, value in meta_items:
            if value not in {None, ""}:
                lines.append(f"- **{label}**：{value}")
        lines.append("")

    outlines = _latest_outlines(session, project.id)
    level_titles = {
        "L1": "L1 总纲",
        "L2": "L2 卷纲",
        "CHAPTER_PLAN": "章节规划",
    }
    for outline in outlines:
        title = level_titles.get(outline.level, outline.level)
        status = "已批准" if outline.status == "approved" else outline.status
        lines.extend(
            [
                f"## {title}",
                "",
                f"_最新版本 v{outline.version_no} · {status}_",
                "",
                (outline.content_md or "").strip() or "（暂无内容）",
                "",
            ]
        )

    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project.id)
        .order_by(Chapter.chapter_no.asc())
    ).all()

    lines.extend(["## 正文", ""])
    if not chapters:
        lines.extend(["（暂无章节）", ""])

    for chapter in chapters:
        content, version = _chapter_content(session, chapter)
        title = chapter.title or "未命名"
        lines.extend(
            [
                f"### 第 {chapter.chapter_no} 章 {title}",
                "",
            ]
        )
        if chapter.summary:
            lines.extend([f"> 规划摘要：{chapter.summary}", ""])
        if chapter.recap:
            lines.extend([f"> 章节回顾：{chapter.recap}", ""])
        if version is not None:
            lines.append(
                f"_导出版本 v{version.version_no} · {version.kind} · {chapter.word_count} 字_"
            )
            lines.append("")
        lines.extend([content.strip() if content else "（暂无正文）", ""])

    return "\n".join(lines).strip() + "\n"


def chapter_export_title(chapter: Chapter) -> str:
    title = chapter.title or "未命名"
    return f"第 {chapter.chapter_no} 章 {title}"


def build_chapter_markdown(session: Session, chapter: Chapter) -> str:
    content, _ = _chapter_content(session, chapter)
    body = content.strip() if content else ""
    return f"# {chapter_export_title(chapter)}\n\n{body}\n"


def safe_export_filename(project_title: str, extension: str) -> str:
    base = re.sub(r'[\\/:*?"<>|\s]+', "_", (project_title or "novel").strip())
    base = base.strip("_.")[:60] or "novel"
    date_text = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"{base}_{date_text}.{extension}"


def safe_chapter_export_filename(chapter: Chapter, extension: str = "md") -> str:
    base = re.sub(
        r'[\\/:*?"<>|\s]+',
        "_",
        chapter_export_title(chapter).strip(),
    )
    base = base.strip("_.")[:80] or f"chapter_{chapter.chapter_no}"
    return f"{base}.{extension}"


def encode_json_export(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)
