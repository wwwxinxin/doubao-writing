from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from app.agents.submission_agent import (
    SUBMISSION_AGENT_NAME,
    SUBMISSION_PROMPT_VERSION,
    SubmissionAgent,
    clean_markdown_output,
)
from app.llm.gateway import ModelNotConfiguredError, llm_gateway
from app.models import (
    Chapter,
    ChapterVersion,
    CharacterStateEvent,
    InspirationProfile,
    Outline,
    Project,
    SettingEntry,
    SettingRelationship,
    SubmissionProfile,
    Volume,
    VolumeGoal,
)
from app.services.draft_service import count_words
from app.services.trace_service import record_model_trace

SUBMISSION_TEXT_FIELDS: dict[str, int] = {
    "pen_name": 120,
    "contact": 300,
    "target_platform": 200,
    "genre_tags": 300,
    "word_count_note": 200,
    "completion_status": 100,
    "selling_points": 8000,
    "synopsis": 12000,
    "outline_md": 50000,
    "character_intro": 12000,
    "author_intro": 4000,
    "notes": 6000,
}
SUBMISSION_FILLED_FIELDS = list(SUBMISSION_TEXT_FIELDS.keys())
SETTING_CATEGORY_LABELS = {
    "character": "人物",
    "faction": "势力",
    "location": "地点",
    "item": "物品",
    "world": "世界观",
}
CHARACTER_STATUS_LABELS = {
    "active": "在场",
    "inactive": "退场",
    "dead": "死亡",
    "missing": "失踪",
    "unknown": "未知",
    "flashback": "回忆提及",
}
STAGE_LABELS = {
    "setup": "构思设定",
    "plot_tree": "剧情树",
    "network": "关系网",
    "writing": "正文写作",
}


class SubmissionError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _clean(value: str | None, limit: int) -> str:
    return (value or "").strip()[:limit]


def _truncate(text: str | None, limit: int) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: max(20, limit - 6)].rstrip() + "……（节选）"


def get_profile(session: Session, project_id: str) -> SubmissionProfile | None:
    return session.exec(
        select(SubmissionProfile).where(SubmissionProfile.project_id == project_id)
    ).first()


def _profile_dict(profile: SubmissionProfile | None, project_id: str) -> dict[str, Any]:
    if profile is None:
        data: dict[str, Any] = {"project_id": project_id}
        for field in SUBMISSION_FILLED_FIELDS:
            data[field] = ""
        data.update(
            {
                "ai_model_name": "",
                "ai_generated_at": None,
                "created_at": None,
                "updated_at": None,
            }
        )
        return data
    data = {"project_id": project_id}
    for field in SUBMISSION_FILLED_FIELDS:
        data[field] = getattr(profile, field, "") or ""
    data.update(
        {
            "ai_model_name": profile.ai_model_name or "",
            "ai_generated_at": profile.ai_generated_at,
            "created_at": profile.created_at,
            "updated_at": profile.updated_at,
        }
    )
    return data


def _latest_outlines(session: Session, project_id: str) -> dict[str, Outline]:
    rows = session.exec(
        select(Outline)
        .where(Outline.project_id == project_id)
        .order_by(Outline.version_no.asc())
    ).all()
    result: dict[str, Outline] = {}
    for row in rows:
        current = result.get(row.level)
        if current is None:
            result[row.level] = row
            continue
        if row.status == "approved" and current.status != "approved":
            result[row.level] = row
        elif row.status == current.status and row.version_no >= current.version_no:
            result[row.level] = row
    return result


def _demote_headings(markdown: str, extra_levels: int = 2) -> str:
    if extra_levels <= 0:
        return markdown
    prefix = "#" * extra_levels

    def _replace(match: re.Match[str]) -> str:
        hashes = match.group(1)[: 6 - extra_levels]
        return f"{prefix}{hashes} "

    return re.sub(r"^(#{1,6})\s+", _replace, markdown, flags=re.MULTILINE)


def build_source_context(session: Session, project: Project) -> tuple[str, dict[str, Any]]:
    settings = session.exec(
        select(SettingEntry).where(SettingEntry.project_id == project.id)
    ).all()
    settings_sorted = sorted(
        settings,
        key=lambda row: (
            list(SETTING_CATEGORY_LABELS.keys()).index(row.category)
            if row.category in SETTING_CATEGORY_LABELS
            else 99,
            row.name,
        ),
    )
    setting_names = {row.id: row.name for row in settings}
    relations = session.exec(
        select(SettingRelationship)
        .where(SettingRelationship.project_id == project.id)
        .order_by(SettingRelationship.created_at.asc())
    ).all()
    volumes = session.exec(
        select(Volume)
        .where(Volume.project_id == project.id)
        .order_by(Volume.order_index.asc())
    ).all()
    goals = session.exec(
        select(VolumeGoal)
        .where(
            VolumeGoal.project_id == project.id,
            VolumeGoal.status == "confirmed",
        )
        .order_by(VolumeGoal.order_index.asc())
    ).all()
    profile = session.exec(
        select(InspirationProfile).where(InspirationProfile.project_id == project.id)
    ).first()
    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project.id)
        .order_by(Chapter.chapter_no.asc())
    ).all()
    state_rows = session.exec(
        select(CharacterStateEvent)
        .where(CharacterStateEvent.project_id == project.id)
        .order_by(CharacterStateEvent.chapter_no.asc())
    ).all()
    latest_states: dict[str, CharacterStateEvent] = {}
    for row in state_rows:
        latest_states[row.entry_id] = row

    outlines = _latest_outlines(session, project.id)
    sections: list[str] = []

    basic_lines = [
        f"书名：《{project.title}》",
        f"题材：{project.genre or '未填写'} / {project.sub_genre or '未填写'}",
        f"目标字数：{project.target_words or '未定'}",
        f"当前阶段：{STAGE_LABELS.get(project.current_stage, project.current_stage)}",
        f"一句话简介：{project.logline or '未填写'}",
        f"风格指南：{project.style_guide or '未填写'}",
    ]
    sections.append("【作品基础信息】\n" + "\n".join(basic_lines))

    if profile and any(
        (getattr(profile, field, "") or "").strip()
        for field in ("premise", "protagonist", "core_conflict", "desired_direction")
    ):
        inspiration_lines = []
        if (profile.premise or "").strip():
            inspiration_lines.append(f"总概要：\n{_truncate(profile.premise, 2600)}")
        if (profile.protagonist or "").strip():
            inspiration_lines.append(f"主角设想：{_truncate(profile.protagonist, 800)}")
        if (profile.core_conflict or "").strip():
            inspiration_lines.append(f"核心冲突：{_truncate(profile.core_conflict, 800)}")
        if (profile.desired_direction or "").strip():
            inspiration_lines.append(f"向往方向：{_truncate(profile.desired_direction, 800)}")
        sections.append("【灵感策划】\n" + "\n".join(inspiration_lines))

    if goals:
        goal_lines = []
        for index, goal in enumerate(goals, start=1):
            parts = [f"第{index}卷《{goal.title}》"]
            if (goal.goal or "").strip():
                parts.append(f"卷目标：{_truncate(goal.goal, 500)}")
            if (goal.plot_direction or "").strip():
                parts.append(f"剧情方向：{_truncate(goal.plot_direction, 700)}")
            if (goal.progression or "").strip():
                parts.append(f"推进节奏：{_truncate(goal.progression, 500)}")
            if (goal.ending_hook or "").strip():
                parts.append(f"卷末钩子：{_truncate(goal.ending_hook, 400)}")
            goal_lines.append("；".join(parts))
        sections.append("【已确认卷目标】\n" + "\n".join(f"- {line}" for line in goal_lines))

    if volumes:
        volume_lines = []
        for volume in volumes:
            text = f"- 第{volume.order_index + 1}卷《{volume.title}》"
            if (volume.summary or "").strip():
                text += f"：{_truncate(volume.summary, 500)}"
            volume_lines.append(text)
        sections.append("【分卷信息】\n" + "\n".join(volume_lines))

    for level, label, limit in (
        ("L1", "L1 总纲", 4200),
        ("L2", "L2 卷纲", 3800),
    ):
        outline = outlines.get(level)
        if outline and (outline.content_md or "").strip():
            sections.append(f"【{label}】\n{_truncate(outline.content_md, limit)}")

    if settings_sorted:
        setting_lines = []
        for row in settings_sorted[:60]:
            category = SETTING_CATEGORY_LABELS.get(row.category, row.category)
            details = [
                f"[{category}] {row.name}",
                f"状态：{row.status}" if row.status else "",
                f"定位：{row.role}" if (row.role or "").strip() else "",
            ]
            if (row.summary or "").strip():
                details.append(f"摘要：{_truncate(row.summary, 260)}")
            if (row.details or "").strip():
                details.append(f"详情：{_truncate(row.details, 420)}")
            if row.first_chapter_no or row.last_chapter_no:
                details.append(
                    f"登场：第{row.first_chapter_no or '?'}章-第{row.last_chapter_no or '?'}章"
                )
            setting_lines.append("- " + "；".join(part for part in details if part))
        sections.append("【设定资料】\n" + "\n".join(setting_lines))

    if relations:
        relation_lines = []
        for rel in relations[:30]:
            source = setting_names.get(rel.source_id, "未知")
            target = setting_names.get(rel.target_id, "未知")
            line = f"- {source} —{rel.relation_type}→ {target}"
            if (rel.description or "").strip():
                line += f"：{_truncate(rel.description, 160)}"
            relation_lines.append(line)
        sections.append("【人物/势力关系】\n" + "\n".join(relation_lines))

    if latest_states:
        state_lines = []
        for entry_id, event in sorted(
            latest_states.items(), key=lambda pair: pair[1].chapter_no
        ):
            name = setting_names.get(entry_id, "未知角色")
            status = CHARACTER_STATUS_LABELS.get(event.status, event.status)
            location = f"，位置：{event.location}" if (event.location or "").strip() else ""
            state_lines.append(
                f"- {name}（第{event.chapter_no}章，{status}{location}）：{_truncate(event.summary, 220)}"
            )
        sections.append("【角色最新状态】\n" + "\n".join(state_lines[:40]))

    if chapters:
        chapter_lines = []
        for chapter in chapters[:80]:
            line = f"- 第{chapter.chapter_no}章《{chapter.title or '未命名'}》（{chapter.word_count}字）"
            if (chapter.summary or "").strip():
                line += f" 规划：{_truncate(chapter.summary, 260)}"
            if (chapter.recap or "").strip():
                line += f" 回顾：{_truncate(chapter.recap, 320)}"
            chapter_lines.append(line)
        sections.append("【章节规划与回顾】\n" + "\n".join(chapter_lines))

        excerpts = []
        written_chapters = [ch for ch in chapters if ch.current_version_id or ch.word_count > 0]
        for chapter in written_chapters[:2]:
            version = (
                session.get(ChapterVersion, chapter.current_version_id)
                if chapter.current_version_id
                else None
            )
            content = (version.content_md if version else None) or ""
            if content.strip():
                excerpts.append(
                    f"第{chapter.chapter_no}章《{chapter.title or '未命名'}》开篇节选：\n{_truncate(content, 700)}"
                )
        if excerpts:
            sections.append("【正文开篇节选】\n" + "\n\n".join(excerpts))

    stats = {
        "source_chapter_count": len(chapters),
        "written_chapter_count": sum(
            1 for chapter in chapters if chapter.current_version_id or chapter.word_count > 0
        ),
        "source_volume_count": len(volumes),
        "source_setting_count": len(settings),
        "source_has_premise": bool(profile and (profile.premise or "").strip()),
        "source_has_outline": bool(outlines),
        "source_goal_count": len(goals),
    }
    return "\n\n".join(sections), stats


def render_markdown(project: Project, profile_data: dict[str, Any]) -> str:
    lines: list[str] = [f"# 《{project.title}》投稿资料", ""]
    info_labels = [
        ("pen_name", "笔名"),
        ("contact", "联系方式"),
        ("target_platform", "目标平台"),
        ("genre_tags", "题材标签"),
        ("word_count_note", "篇幅/字数"),
        ("completion_status", "完成状态"),
    ]
    info_lines = [
        f"- **{label}**：{profile_data.get(key, '').strip()}"
        for key, label in info_labels
        if (profile_data.get(key) or "").strip()
    ]
    any_content = False
    if info_lines:
        any_content = True
        lines.extend(["## 投稿信息", "", *info_lines, ""])

    for key, heading in (
        ("selling_points", "作品卖点"),
        ("synopsis", "作品简介"),
    ):
        value = (profile_data.get(key) or "").strip()
        if value:
            any_content = True
            lines.extend([f"## {heading}", "", value, ""])

    outline = (profile_data.get("outline_md") or "").strip()
    if outline:
        any_content = True
        lines.extend(["## 投稿大纲", "", _demote_headings(outline, 2), ""])

    for key, heading in (
        ("character_intro", "人物小传"),
        ("author_intro", "作者简介"),
        ("notes", "备注"),
    ):
        value = (profile_data.get(key) or "").strip()
        if value:
            any_content = True
            lines.extend([f"## {heading}", "", value, ""])

    if not any_content:
        lines.extend(["（尚未填写投稿资料）", ""])
    return "\n".join(lines).strip() + "\n"


def _build_stats(
    profile: SubmissionProfile | None,
    source_stats: dict[str, Any],
) -> dict[str, Any]:
    data = _profile_dict(profile, "")
    filled = 0
    total_chars = 0
    for field in SUBMISSION_FILLED_FIELDS:
        value = (data.get(field) or "").strip()
        if value:
            filled += 1
            total_chars += count_words(value)
    return {
        "has_profile": profile is not None,
        "has_outline": bool((data.get("outline_md") or "").strip()),
        "has_synopsis": bool((data.get("synopsis") or "").strip()),
        "has_selling_points": bool((data.get("selling_points") or "").strip()),
        "filled_field_count": filled,
        "total_chars": total_chars,
        "source_chapter_count": int(source_stats.get("source_chapter_count", 0)),
        "written_chapter_count": int(source_stats.get("written_chapter_count", 0)),
        "source_volume_count": int(source_stats.get("source_volume_count", 0)),
        "source_setting_count": int(source_stats.get("source_setting_count", 0)),
        "source_has_premise": bool(source_stats.get("source_has_premise", False)),
    }


def build_overview_summary(session: Session, project_id: str) -> dict[str, Any]:
    profile = get_profile(session, project_id)
    data = _profile_dict(profile, project_id)
    filled_fields = [
        field for field in SUBMISSION_FILLED_FIELDS if (data.get(field) or "").strip()
    ]
    return {
        "has_profile": profile is not None,
        "has_outline": bool((data.get("outline_md") or "").strip()),
        "has_synopsis": bool((data.get("synopsis") or "").strip()),
        "has_selling_points": bool((data.get("selling_points") or "").strip()),
        "filled_field_count": len(filled_fields),
        "total_chars": sum(count_words(data.get(field) or "") for field in SUBMISSION_FILLED_FIELDS),
    }


def build_payload(session: Session, project: Project) -> dict[str, Any]:
    profile = get_profile(session, project.id)
    profile_data = _profile_dict(profile, project.id)
    _, source_stats = build_source_context(session, project)
    return {
        "project_id": project.id,
        "profile": profile_data,
        "stats": _build_stats(profile, source_stats),
        "rendered_md": render_markdown(project, profile_data),
    }


def update_profile(session: Session, project: Project, payload: Any) -> dict[str, Any]:
    profile = get_profile(session, project.id)
    now = _utcnow()
    if profile is None:
        profile = SubmissionProfile(project_id=project.id, created_at=now)
    provided = set(getattr(payload, "model_fields_set", set()) or set())
    for field, limit in SUBMISSION_TEXT_FIELDS.items():
        if field in provided:
            value = getattr(payload, field, None)
            setattr(profile, field, _clean(value, limit))
    if "ai_model_name" in provided:
        profile.ai_model_name = _clean(getattr(payload, "ai_model_name", None), 120)
    if "ai_generated_at" in provided:
        profile.ai_generated_at = getattr(payload, "ai_generated_at", None)
    profile.updated_at = now
    project.updated_at = now
    session.add(profile)
    session.add(project)
    try:
        session.commit()
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        raise SubmissionError(f"保存投稿资料失败：{exc}", 500) from exc
    session.refresh(profile)
    return build_payload(session, project)


def _record_trace(
    *,
    project_id: str,
    prompt_version: str,
    messages: list[dict[str, str]],
    latency_ms: int,
    status: str,
    content: str | None = None,
    usage: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> None:
    record_model_trace(
        project_id=project_id,
        agent_name=SUBMISSION_AGENT_NAME,
        prompt_version=prompt_version,
        messages=messages,
        response_content=content,
        usage=usage,
        latency_ms=latency_ms,
        status=status,
        error_message=error_message,
    )


async def generate_outline(
    session: Session,
    project: Project,
    instruction: str | None = None,
) -> dict[str, Any]:
    source_context, source_stats = build_source_context(session, project)
    if not (
        source_stats["source_chapter_count"]
        or source_stats["source_setting_count"]
        or source_stats["source_volume_count"]
        or source_stats["source_has_premise"]
        or source_stats["source_has_outline"]
        or source_stats["source_goal_count"]
    ):
        raise SubmissionError(
            "作品资料还太少。请先填写灵感总概要、大纲或设定资料，至少写完一章后再生成投稿大纲。",
            400,
        )
    instruction_text = _clean(instruction, 2000) or None
    messages = SubmissionAgent.build_outline_messages(
        project, source_context, instruction=instruction_text
    )
    started = time.perf_counter()
    try:
        raw_content, usage = await llm_gateway.chat(
            messages,
            temperature=0.55,
            max_tokens=6500,
        )
    except ModelNotConfiguredError as exc:
        raise SubmissionError(str(exc), 400) from exc
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - started) * 1000)
        _record_trace(
            project_id=project.id,
            prompt_version=SUBMISSION_PROMPT_VERSION,
            messages=messages,
            latency_ms=latency,
            status="failed",
            error_message=str(exc),
        )
        raise SubmissionError(f"模型生成失败：{exc}", 502) from exc
    latency = int((time.perf_counter() - started) * 1000)
    content = clean_markdown_output(raw_content)
    if len(content) < 120:
        _record_trace(
            project_id=project.id,
            prompt_version=SUBMISSION_PROMPT_VERSION,
            messages=messages,
            latency_ms=latency,
            status="parse_error",
            content=raw_content,
            usage=usage,
            error_message="模型返回的投稿大纲过短或为空",
        )
        raise SubmissionError("模型返回的投稿大纲过短或为空，请重试或补充投稿要求。", 502)

    _record_trace(
        project_id=project.id,
        prompt_version=SUBMISSION_PROMPT_VERSION,
        messages=messages,
        latency_ms=latency,
        status="success",
        content=raw_content,
        usage=usage,
    )
    generated_at = _utcnow().isoformat()
    return {
        "outline_md": content,
        "model_name": llm_gateway.model or "",
        "prompt_version": SUBMISSION_PROMPT_VERSION,
        "generated_at": generated_at,
        "source_chapter_count": source_stats["source_chapter_count"],
        "source_volume_count": source_stats["source_volume_count"],
        "source_setting_count": source_stats["source_setting_count"],
    }