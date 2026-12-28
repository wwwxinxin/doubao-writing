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
    CharacterStateEvent,
    ConsistencyDismissal,
    FactEvent,
    InspirationProfile,
    InspirationRevision,
    Job,
    JobEvent,
    MaterialItem,
    ModelTrace,
    Outline,
    Project,
    ReverseAnalysisReport,
    SettingEntry,
    SettingRelationship,
    SubmissionProfile,
    Volume,
    VolumeGoal,
    WritingGoal,
)
from app.services.fact_service import build_continuity_overview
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
    volumes = session.exec(
        select(Volume)
        .where(Volume.project_id == project.id)
        .order_by(Volume.order_index.asc(), Volume.created_at.asc())
    ).all()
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
    reverse_reports = session.exec(
        select(ReverseAnalysisReport)
        .where(ReverseAnalysisReport.project_id == project.id)
        .order_by(ReverseAnalysisReport.created_at.asc())
    ).all()
    setting_entries = session.exec(
        select(SettingEntry)
        .where(SettingEntry.project_id == project.id)
        .order_by(SettingEntry.created_at.asc())
    ).all()
    setting_relationships = session.exec(
        select(SettingRelationship)
        .where(SettingRelationship.project_id == project.id)
        .order_by(SettingRelationship.created_at.asc())
    ).all()
    character_states = session.exec(
        select(CharacterStateEvent)
        .where(CharacterStateEvent.project_id == project.id)
        .order_by(CharacterStateEvent.entry_id.asc(), CharacterStateEvent.chapter_no.asc())
    ).all()
    consistency_dismissals = session.exec(
        select(ConsistencyDismissal)
        .where(ConsistencyDismissal.project_id == project.id)
        .order_by(ConsistencyDismissal.created_at.asc())
    ).all()
    writing_goals = session.exec(
        select(WritingGoal)
        .where(WritingGoal.project_id == project.id)
        .order_by(WritingGoal.created_at.asc())
    ).all()
    inspiration_profiles = session.exec(
        select(InspirationProfile)
        .where(InspirationProfile.project_id == project.id)
        .order_by(InspirationProfile.created_at.asc())
    ).all()
    inspiration_revisions = session.exec(
        select(InspirationRevision)
        .where(InspirationRevision.project_id == project.id)
        .order_by(InspirationRevision.created_at.asc())
    ).all()
    volume_goals = session.exec(
        select(VolumeGoal)
        .where(VolumeGoal.project_id == project.id)
        .order_by(VolumeGoal.order_index.asc(), VolumeGoal.created_at.asc())
    ).all()
    material_items = session.exec(
        select(MaterialItem)
        .where(MaterialItem.project_id == project.id)
        .order_by(MaterialItem.created_at.asc())
    ).all()
    submission_profiles = session.exec(
        select(SubmissionProfile)
        .where(SubmissionProfile.project_id == project.id)
        .order_by(SubmissionProfile.created_at.asc())
    ).all()

    return {
        "export_format": EXPORT_FORMAT,
        "export_version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "project": project.model_dump(mode="json"),
        "volumes": _jsonable_rows(volumes),
        "setting_entries": _jsonable_rows(setting_entries),
        "setting_relationships": _jsonable_rows(setting_relationships),
        "character_states": _jsonable_rows(character_states),
        "consistency_dismissals": _jsonable_rows(consistency_dismissals),
        "writing_goals": _jsonable_rows(writing_goals),
        "inspiration_profiles": _jsonable_rows(inspiration_profiles),
        "inspiration_revisions": _jsonable_rows(inspiration_revisions),
        "volume_goals": _jsonable_rows(volume_goals),
        "material_items": _jsonable_rows(material_items),
        "submission_profiles": _jsonable_rows(submission_profiles),
        "outlines": _jsonable_rows(outlines),
        "chapters": _jsonable_rows(chapters),
        "chapter_versions": _jsonable_rows(versions),
        "chapter_reviews": _jsonable_rows(reviews),
        "fact_events": _jsonable_rows(facts),
        "jobs": _jsonable_rows(jobs),
        "job_events": _jsonable_rows(job_events),
        "model_traces": _jsonable_rows(traces),
        "reverse_analysis_reports": _jsonable_rows(reverse_reports),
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


FACT_EVENT_TYPE_TEXT = {
    "fact": "事实",
    "state_change": "状态变化",
    "knowledge": "角色认知",
    "foreshadow_plant": "伏笔埋设",
    "foreshadow_advance": "伏笔推进",
    "foreshadow_recover": "伏笔回收",
}

FACT_STATUS_TEXT = {
    "proposed": "待确认",
    "confirmed": "已确认",
    "rejected": "已忽略",
    "archived": "已归档",
}


def _markdown_inline(value: Any) -> str:
    text = str(value or "").strip()
    return re.sub(r"\s+", " ", text).replace("|", "\\|")


def build_fact_ledger_markdown(
    session: Session,
    project: Project,
    status: str | None = None,
) -> str:
    """按章节顺序导出事实、状态变化和伏笔账本。"""
    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project.id)
        .order_by(Chapter.chapter_no.asc())
    ).all()
    chapter_map = {chapter.id: chapter for chapter in chapters}

    statement = select(FactEvent).where(FactEvent.project_id == project.id)
    if status:
        statement = statement.where(FactEvent.status == status)
    facts = session.exec(
        statement.order_by(FactEvent.chapter_id.asc(), FactEvent.created_at.asc())
    ).all()

    def sort_key(fact: FactEvent) -> tuple[int, str]:
        chapter = chapter_map.get(fact.chapter_id)
        return (chapter.chapter_no if chapter else 10**9, fact.created_at.isoformat())

    facts = sorted(facts, key=sort_key)
    status_counts = {
        item_status: sum(fact.status == item_status for fact in facts)
        for item_status in ("confirmed", "proposed", "rejected", "archived")
    }

    lines = [
        f"# {project.title} · 事实账本",
        "",
        f"> 由豆包写作导出 · {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "## 统计",
        "",
        f"- 总计：{len(facts)} 条",
        f"- 已确认：{status_counts['confirmed']} 条",
        f"- 待确认：{status_counts['proposed']} 条",
        f"- 已忽略：{status_counts['rejected']} 条",
        f"- 已归档（GC）：{status_counts['archived']} 条",
        "",
    ]

    if status:
        lines.extend([f"_仅导出状态：{FACT_STATUS_TEXT.get(status, status)}_", ""])

    if not facts:
        lines.extend(["## 明细", "", "（暂无符合条件的事实记录）", ""])
        return "\n".join(lines).strip() + "\n"

    grouped: list[tuple[str, list[FactEvent]]] = []
    current_title: str | None = None
    current_items: list[FactEvent] = []

    for fact in facts:
        chapter = chapter_map.get(fact.chapter_id)
        if chapter is None:
            title = "未绑定章节"
        else:
            title = chapter_export_title(chapter)

        if title != current_title:
            if current_title is not None:
                grouped.append((current_title, current_items))
            current_title = title
            current_items = []
        current_items.append(fact)

    if current_title is not None:
        grouped.append((current_title, current_items))

    lines.extend(["## 明细", ""])
    for title, items in grouped:
        lines.extend([f"### {title}", ""])
        for fact in items:
            event_text = FACT_EVENT_TYPE_TEXT.get(fact.event_type, fact.event_type)
            status_text = FACT_STATUS_TEXT.get(fact.status, fact.status)
            source_text = "人工" if fact.source == "manual" else "AI"
            entity = _markdown_inline(fact.entity_name) or "未命名实体"
            lines.append(
                f"- **[{event_text}]** {entity} · {status_text} · {source_text}"
            )
            lines.append(f"  - {_markdown_inline(fact.content)}")

            try:
                payload = json.loads(fact.payload_json or "{}")
            except json.JSONDecodeError:
                payload = {}
            if isinstance(payload, dict):
                meta_parts = []
                if payload.get("foreshadow_title"):
                    meta_parts.append(f"伏笔：{_markdown_inline(payload['foreshadow_title'])}")
                if payload.get("foreshadow_key"):
                    meta_parts.append(f"键：`{_markdown_inline(payload['foreshadow_key'])}`")
                if payload.get("knowledge_title"):
                    meta_parts.append(f"认知：{_markdown_inline(payload['knowledge_title'])}")
                if payload.get("knowledge_state"):
                    meta_parts.append(f"状态：`{_markdown_inline(payload['knowledge_state'])}`")
                if fact.confidence is not None:
                    meta_parts.append(f"置信度：{fact.confidence:.2f}")
                if meta_parts:
                    lines.append(f"  - {' · '.join(meta_parts)}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


CHAPTER_STATUS_TEXT = {
    "planned": "待生成",
    "draft": "草稿",
    "generating": "生成中",
    "reviewing": "审稿中",
    "completed": "已完成",
    "locked": "已锁定",
}

FORESHADOW_STATUS_TEXT = {
    "open": "已埋设",
    "advanced": "已推进",
    "recovered": "已回收",
}


def _markdown_quote(text: str | None) -> str:
    content = (text or "").strip()
    if not content:
        return "> （暂无）"
    return "\n".join(f"> {line}" if line.strip() else ">" for line in content.splitlines())


def build_reverse_analysis_markdown(session: Session, project: Project) -> str:
    """聚合章节摘要、回顾和事实账本，供反向拆书与结构分析。"""
    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project.id)
        .order_by(Chapter.chapter_no.asc())
    ).all()
    overview = build_continuity_overview(
        session, project.id, timeline_limit=1000
    )

    total_words = sum(chapter.word_count or 0 for chapter in chapters)
    summary_count = sum(bool((chapter.summary or "").strip()) for chapter in chapters)
    recap_count = sum(bool((chapter.recap or "").strip()) for chapter in chapters)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        f"# {project.title} · 反向拆书资料包",
        "",
        f"> 由豆包写作导出 · {now}",
        "> 本资料包聚焦章节结构、情节回顾、实体状态与伏笔脉络；完整正文请另行导出 Markdown 合集。",
        "",
        "## 全书概览",
        "",
        f"- 章节数：{len(chapters)}",
        f"- 记录字数：{total_words}",
        f"- 规划摘要：{summary_count} 章",
        f"- 章节回顾：{recap_count} 章",
        f"- 实体/状态卡：{overview.get('entity_count', 0)} 个",
        f"- 伏笔事件组：{overview.get('foreshadow_count', 0)} 组",
        f"- 未回收伏笔：{overview.get('open_foreshadow_count', 0)} 组",
        f"- 长期未推进提醒：{overview.get('stale_foreshadow_count', 0)} 组",
        "",
        "## 章节结构与回顾",
        "",
    ]

    if not chapters:
        lines.extend(["（暂无章节）", ""])

    for chapter in chapters:
        status = CHAPTER_STATUS_TEXT.get(chapter.status or "", chapter.status or "未知")
        title = chapter.title or "未命名"
        lines.extend(
            [
                f"### 第 {chapter.chapter_no} 章 {title}",
                "",
                f"- 状态：{status} · 字数：{chapter.word_count or 0}",
                "",
                "**规划摘要**",
                "",
                _markdown_quote(chapter.summary),
                "",
                "**章节回顾**",
                "",
                _markdown_quote(chapter.recap),
                "",
            ]
        )

    lines.extend(["## 实体当前状态", ""])
    entities = overview.get("entities") or []
    if not entities:
        lines.extend(["（暂无已确认实体状态）", ""])
    for entity in entities:
        first_no = entity.get("first_chapter_no")
        last_no = entity.get("last_chapter_no")
        if first_no and last_no and first_no != last_no:
            range_text = f"第 {first_no}–{last_no} 章"
        elif first_no:
            range_text = f"第 {first_no} 章"
        else:
            range_text = "章节未知"
        lines.extend(
            [
                f"### {entity.get('entity_name') or '未命名实体'}",
                "",
                f"- 类型：{entity.get('entity_type') or 'other'} · 出现：{range_text} · {entity.get('mention_count', 0)} 条记录",
                f"- 当前状态：{entity.get('current_state') or '暂无状态变化记录'}",
                "",
            ]
        )

    lines.extend(["## 伏笔脉络", ""])
    foreshadows = overview.get("foreshadows") or []
    if not foreshadows:
        lines.extend(["（暂无已确认伏笔）", ""])
    for item in foreshadows:
        status = FORESHADOW_STATUS_TEXT.get(item.get("status"), item.get("status") or "未知")
        planted = item.get("planted_chapter_no")
        latest = item.get("latest_chapter_no")
        meta = [status]
        if planted:
            meta.append(f"埋于第 {planted} 章")
        if latest and latest != planted:
            meta.append(f"最近第 {latest} 章")
        if item.get("reminder_reason"):
            meta.append(str(item["reminder_reason"]))
        lines.extend(
            [
                f"### {item.get('title') or '未命名伏笔'}",
                "",
                f"- {' · '.join(meta)}",
                f"- 最近内容：{item.get('latest_content') or '（暂无）'}",
                "",
            ]
        )

    lines.extend(["## 事实时间线", ""])
    timeline = overview.get("timeline") or []
    if not timeline:
        lines.extend(["（暂无已确认事实）", ""])
    for item in timeline:
        chapter_no = item.get("chapter_no")
        chapter_text = f"第 {chapter_no} 章" if chapter_no else "未绑定章节"
        event_text = FACT_EVENT_TYPE_TEXT.get(
            item.get("event_type"), item.get("event_type") or "事实"
        )
        entity_name = item.get("entity_name") or ""
        prefix = f"- **{chapter_text} · {event_text}**"
        if entity_name:
            prefix += f"（{entity_name}）"
        lines.append(f"{prefix}：{_markdown_inline(item.get('content'))}")
    if timeline:
        lines.append("")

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
