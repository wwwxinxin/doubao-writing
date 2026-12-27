from __future__ import annotations

import json
import time
from typing import Any, Callable

from sqlalchemy import func
from sqlmodel import Session, select

from app.agents.reverse_analysis_agent import ReverseAnalysisAgent
from app.database import engine
from app.llm.gateway import llm_gateway
from app.models import Chapter, Job, Project, ReverseAnalysisReport
from app.services import job_control, job_service, version_diff_service
from app.services.fact_service import build_continuity_overview
from app.services.trace_service import record_model_trace

MAX_CONTEXT_CHARS = 50_000
REVERSE_ANALYSIS_JOB_TYPE = "reverse_analysis_generate"


class ReverseAnalysisError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class ReverseAnalysisCancelled(RuntimeError):
    """后台拆书任务被用户取消。"""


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


def list_reports_page(
    session: Session,
    project_id: str,
    *,
    offset: int = 0,
    limit: int = 10,
    query: str = "",
) -> tuple[list[ReverseAnalysisReport], int]:
    """分页查询拆书报告，并支持按标题关键字筛选。"""
    offset = max(0, int(offset or 0))
    limit = max(1, min(50, int(limit or 10)))
    keyword = (query or "").strip()
    statement = select(ReverseAnalysisReport).where(
        ReverseAnalysisReport.project_id == project_id
    )
    count_statement = select(func.count()).select_from(ReverseAnalysisReport).where(
        ReverseAnalysisReport.project_id == project_id
    )
    if keyword:
        pattern = f"%{keyword}%"
        statement = statement.where(ReverseAnalysisReport.title.like(pattern))
        count_statement = count_statement.where(ReverseAnalysisReport.title.like(pattern))
    total = int(session.exec(count_statement).one() or 0)
    reports = list(
        session.exec(
            statement.order_by(ReverseAnalysisReport.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return reports, total


def _section_headings(markdown: str) -> list[str]:
    headings: list[str] = []
    for line in (markdown or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            if title:
                headings.append(title)
    return headings


def compare_reports(
    session: Session,
    project_id: str,
    left_id: str,
    right_id: str,
) -> dict[str, Any]:
    """对比两份拆书报告：逐行差异 + 指标变化 + 章节标题变化。"""
    left = get_report(session, project_id, left_id)
    right = get_report(session, project_id, right_id)
    if left is None or right is None:
        raise ReverseAnalysisError("拆书报告不存在", status_code=404)

    left_data = report_to_dict(left)
    right_data = report_to_dict(right)
    diff = version_diff_service.compare_texts(left.content_md, right.content_md)
    left_headings = _section_headings(left.content_md or "")
    right_headings = _section_headings(right.content_md or "")
    left_set, right_set = set(left_headings), set(right_headings)
    stats_left = left_data.get("stats") or {}
    stats_right = right_data.get("stats") or {}
    keys = sorted(set(stats_left) | set(stats_right))
    stats_changes: dict[str, dict[str, Any]] = {}
    for key in keys:
        left_value = stats_left.get(key)
        right_value = stats_right.get(key)
        if isinstance(left_value, (int, float)) and isinstance(right_value, (int, float)):
            delta = right_value - left_value
            if delta:
                stats_changes[key] = {"left": left_value, "right": right_value, "delta": delta}
        elif left_value != right_value:
            stats_changes[key] = {"left": left_value, "right": right_value, "delta": None}

    return {
        "left": left_data,
        "right": right_data,
        "diff": diff,
        "summary": {
            "left_title": left_data["title"],
            "right_title": right_data["title"],
            "left_created_at": left.created_at,
            "right_created_at": right.created_at,
            "added_headings": [item for item in right_headings if item not in left_set],
            "removed_headings": [item for item in left_headings if item not in right_set],
            "stats_changes": stats_changes,
        },
    }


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
    *,
    on_progress: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> dict[str, Any]:
    context, stats = build_analysis_context(session, project)
    if not has_analysis_material(stats):
        raise ReverseAnalysisError(
            "暂无可分析资料：请先生成章节回顾、规划摘要或确认事实后再试。",
            status_code=400,
        )
    if on_progress:
        on_progress(20, "已整理章节摘要、事实、伏笔和时间线，正在准备提示词")
    if cancel_check:
        cancel_check()

    messages = ReverseAnalysisAgent.build_messages(project.title, context)
    started = time.perf_counter()
    if on_progress:
        on_progress(35, "正在调用模型生成拆书报告，请稍候")
    if cancel_check:
        cancel_check()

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

    # 模型调用无法中途打断：如果期间用户点了取消，则丢弃结果、不保存报告。
    if cancel_check:
        try:
            cancel_check()
        except ReverseAnalysisCancelled:
            record_model_trace(
                project_id=project.id,
                agent_name=ReverseAnalysisAgent.name,
                prompt_version=ReverseAnalysisAgent.prompt_version,
                messages=messages,
                response_content=(content or "").strip(),
                usage=usage,
                latency_ms=int((time.perf_counter() - started) * 1000),
                status="cancelled",
                error_message="用户已取消拆书报告生成",
            )
            raise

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
    if on_progress:
        on_progress(85, "报告已生成，正在写入历史记录")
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
    if on_progress:
        on_progress(95, "拆书报告已保存")
    return result


async def run_reverse_analysis_job(job_id: str) -> None:
    """后台执行 AI 拆书任务，支持取消、进度事件和通过通用任务 SSE 订阅。"""
    cancel_event = job_control.register(job_id)
    try:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None or job.status not in {"queued", "running"}:
                return
            project = session.get(Project, job.project_id)
            if project is None:
                raise ReverseAnalysisError("项目不存在", status_code=404)

            job_service.mark_running(session, job, "正在整理拆书资料")
            job_service.append_event(
                session,
                job,
                "start",
                {"job_type": REVERSE_ANALYSIS_JOB_TYPE, "message": "开始生成 AI 拆书报告"},
            )

            def on_progress(progress: int, message: str) -> None:
                job_service.heartbeat_job(session, job, progress=progress, message=message)
                job_service.append_event(
                    session,
                    job,
                    "progress",
                    {"progress": progress, "message": message},
                )

            def cancel_check() -> None:
                if cancel_event.is_set():
                    raise ReverseAnalysisCancelled("用户已取消拆书报告生成")

            try:
                report = await generate_reverse_analysis(
                    session,
                    project,
                    on_progress=on_progress,
                    cancel_check=cancel_check,
                )
                result_data = {
                    "report_id": report["id"],
                    "title": report["title"],
                    "stats": report.get("stats") or {},
                    "cancelled": False,
                }
                job_service.append_event(session, job, "done", result_data)
                job_service.mark_succeeded(
                    session, job, result_data, "AI 拆书报告已生成"
                )
            except ReverseAnalysisCancelled as exc:
                result_data = {
                    "cancelled": True,
                    "message": str(exc),
                }
                job_service.append_event(session, job, "done", result_data)
                job_service.mark_cancelled(session, job, "拆书报告生成已取消")
    except Exception as exc:  # noqa: BLE001 - 后台任务需要落失败状态
        with Session(engine) as error_session:
            failed_job = error_session.get(Job, job_id)
            if failed_job is not None and failed_job.status not in {
                "succeeded",
                "cancelled",
                "failed",
            }:
                try:
                    job_service.append_event(
                        error_session,
                        failed_job,
                        "error",
                        {"message": str(exc)},
                    )
                finally:
                    job_service.mark_failed(error_session, failed_job, exc)
    finally:
        job_control.unregister(job_id)
