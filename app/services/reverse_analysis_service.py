from __future__ import annotations

import json
import time
from typing import Any

from sqlmodel import Session, select

from app.agents.reverse_analysis_agent import ReverseAnalysisAgent
from app.llm.gateway import llm_gateway
from app.models import Chapter, Project, ReverseAnalysisReport
from app.services.fact_service import build_continuity_overview
from app.services.trace_service import record_model_trace

MAX_CONTEXT_CHARS = 50_000


class ReverseAnalysisError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def _clip(text: str, limit: int) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[:limit] + "\n……（资料过长，已截断）"


def build_analysis_context(session: Session, project: Project) -> tuple[str, dict[str, int]]:
    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project.id)
        .order_by(Chapter.chapter_no.asc())
    ).all()

    overview = build_continuity_overview(
        session, project.id, timeline_limit=300
    )

    summary_count = sum(bool((chapter.summary or "").strip()) for chapter in chapters)
    recap_count = sum(bool((chapter.recap or "").strip()) for chapter in chapters)
    entity_count = int(overview.get("entity_count") or 0)
    foreshadow_count = int(overview.get("foreshadow_count") or 0)
    timeline_count = len(overview.get("timeline") or [])

    lines = [
        f"题材：{project.genre or '未填写'}",
        f"子题材：{project.sub_genre or '未填写'}",
        f"一句话简介：{project.logline or '未填写'}",
        f"章节总数：{len(chapters)}",
        f"有规划摘要章节：{summary_count}",
        f"有章节回顾章节：{recap_count}",
        "",
        "## 章节摘要与回顾",
    ]

    for chapter in chapters:
        lines.append(
            f"### 第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》"
            f"（{chapter.word_count or 0} 字）"
        )
        lines.append(f"规划摘要：{(chapter.summary or '').strip() or '无'}")
        lines.append(f"章节回顾：{(chapter.recap or '').strip() or '无'}")
        lines.append("")

    lines.append("## 实体当前状态")
    entities = overview.get("entities") or []
    if not entities:
        lines.append("无已确认实体状态。")
    for entity in entities:
        chapter_range = (
            f"第 {entity.get('first_chapter_no')}-{entity.get('last_chapter_no')} 章"
            if entity.get("first_chapter_no")
            else "章节未知"
        )
        lines.append(
            f"- {entity.get('entity_name')}（{entity.get('entity_type')}，{chapter_range}，"
            f"{entity.get('mention_count', 0)} 条）：{entity.get('current_state') or '无状态变化'}"
        )

    lines.extend(["", "## 伏笔脉络"])
    foreshadows = overview.get("foreshadows") or []
    if not foreshadows:
        lines.append("无已确认伏笔。")
    for item in foreshadows:
        lines.append(
            f"- {item.get('title')}｜状态：{item.get('status')}｜"
            f"埋设：第 {item.get('planted_chapter_no') or '未知'} 章｜"
            f"最近：第 {item.get('latest_chapter_no') or '未知'} 章｜"
            f"{item.get('latest_content') or ''}"
        )

    lines.extend(["", "## 最近事实时间线"])
    timeline = overview.get("timeline") or []
    if not timeline:
        lines.append("无已确认事实。")
    for item in timeline:
        chapter_text = (
            f"第 {item.get('chapter_no')} 章" if item.get("chapter_no") else "未绑定章节"
        )
        entity_name = item.get("entity_name") or ""
        lines.append(
            f"- {chapter_text}｜{item.get('event_type')}｜{entity_name}：{item.get('content')}"
        )

    context = _clip("\n".join(lines), MAX_CONTEXT_CHARS)
    stats = {
        "chapter_count": len(chapters),
        "summary_count": summary_count,
        "recap_count": recap_count,
        "entity_count": entity_count,
        "foreshadow_count": foreshadow_count,
        "timeline_count": timeline_count,
    }
    return context, stats


def has_analysis_material(stats: dict[str, int]) -> bool:
    return any(
        stats.get(key, 0) > 0
        for key in (
            "summary_count",
            "recap_count",
            "entity_count",
            "foreshadow_count",
            "timeline_count",
        )
    )


def report_to_dict(report: ReverseAnalysisReport, *, include_content: bool = True) -> dict[str, Any]:
    try:
        stats = json.loads(report.stats_json or "{}")
    except (json.JSONDecodeError, TypeError):
        stats = {}
    if not isinstance(stats, dict):
        stats = {}

    data: dict[str, Any] = {
        "id": report.id,
        "title": (report.title or "").strip() or "AI 拆书报告",
        "prompt_version": report.prompt_version,
        "stats": stats,
        "created_at": report.created_at,
    }
    if include_content:
        data["markdown"] = report.content_md
    return data


def list_reports(session: Session, project_id: str) -> list[ReverseAnalysisReport]:
    return list(
        session.exec(
            select(ReverseAnalysisReport)
            .where(ReverseAnalysisReport.project_id == project_id)
            .order_by(ReverseAnalysisReport.created_at.desc())
        ).all()
    )


def get_report(
    session: Session,
    project_id: str,
    report_id: str,
) -> ReverseAnalysisReport | None:
    return session.exec(
        select(ReverseAnalysisReport).where(
            ReverseAnalysisReport.id == report_id,
            ReverseAnalysisReport.project_id == project_id,
        )
    ).first()


def rename_report(
    session: Session,
    report: ReverseAnalysisReport,
    title: str,
) -> ReverseAnalysisReport:
    report.title = title.strip()
    session.add(report)
    session.commit()
    session.refresh(report)
    return report


def delete_report(session: Session, report: ReverseAnalysisReport) -> None:
    session.delete(report)
    session.commit()


async def generate_reverse_analysis(
    session: Session,
    project: Project,
) -> dict[str, Any]:
    context, stats = build_analysis_context(session, project)
    if not has_analysis_material(stats):
        raise ReverseAnalysisError(
            "暂无可分析资料：请先生成章节回顾、规划摘要或确认事实后再试。",
            status_code=400,
        )

    messages = ReverseAnalysisAgent.build_messages(project.title, context)
    started = time.perf_counter()

    try:
        content, usage = await llm_gateway.chat(
            messages,
            temperature=0.3,
            max_tokens=10000,
        )
    except Exception as exc:  # noqa: BLE001 - 记录模型调用失败并转成接口错误
        record_model_trace(
            project_id=project.id,
            agent_name=ReverseAnalysisAgent.name,
            prompt_version=ReverseAnalysisAgent.prompt_version,
            messages=messages,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="failed",
            error_message=str(exc),
        )
        raise ReverseAnalysisError(f"反向拆书分析失败：{exc}") from exc

    markdown = (content or "").strip()
    if not markdown:
        record_model_trace(
            project_id=project.id,
            agent_name=ReverseAnalysisAgent.name,
            prompt_version=ReverseAnalysisAgent.prompt_version,
            messages=messages,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="parse_error",
            error_message="模型返回空内容",
        )
        raise ReverseAnalysisError("模型未返回有效的拆书报告")

    latency_ms = int((time.perf_counter() - started) * 1000)
    truncated = (usage or {}).get("finish_reason") == "length"
    if truncated:
        stats = dict(stats)
        stats["truncated"] = True
        markdown += (
            "\n\n---\n\n> ⚠️ 本报告达到模型单次输出上限，内容可能未写完。"
            "建议缩短资料范围后重新生成。"
        )
    record_model_trace(
        project_id=project.id,
        agent_name=ReverseAnalysisAgent.name,
        prompt_version=ReverseAnalysisAgent.prompt_version,
        messages=messages,
        response_content=markdown,
        usage=usage,
        latency_ms=latency_ms,
        status="success",
    )

    report = ReverseAnalysisReport(
        project_id=project.id,
        title=f"AI 拆书报告 {time.strftime('%Y-%m-%d %H:%M')}",
        prompt_version=ReverseAnalysisAgent.prompt_version,
        content_md=markdown,
        stats_json=json.dumps(stats, ensure_ascii=False),
        usage_json=json.dumps(usage or {}, ensure_ascii=False),
    )
    session.add(report)
    session.commit()
    session.refresh(report)

    result = report_to_dict(report)
    result["usage"] = usage or {}
    return result
