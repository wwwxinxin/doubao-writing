from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, desc, select

from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.agents.planning_agent import PlanningAgent
from app.config import settings
from app.database import get_session
from app.llm.gateway import ModelNotConfiguredError, llm_gateway
from app.models import Chapter, Outline, Project
from app.schemas import (
    ChapterPlanGenerateRequest,
    ChapterPlanGenerateResponse,
    OutlineGenerateRequest,
    OutlineRead,
    OutlineUpdate,
)
from app.services import inspiration_service
from app.services.trace_service import record_model_trace

router = APIRouter()


def get_latest_outline(session: Session, project_id: str, level: str) -> Outline | None:
    return session.exec(
        select(Outline)
        .where(Outline.project_id == project_id, Outline.level == level)
        .order_by(desc(Outline.version_no))
    ).first()


def require_approved(outline: Outline | None, level_name: str) -> Outline:
    if not outline:
        raise HTTPException(status_code=409, detail=f"请先生成并批准{level_name}。")
    if not outline.locked or outline.status != "approved":
        raise HTTPException(status_code=409, detail=f"请先批准当前{level_name}版本，再进入下一阶段。")
    return outline


async def generate_structured_outline(
    *,
    project_id: str,
    messages: list[dict[str, str]],
    agent_name: str,
    prompt_version: str,
    renderer: Callable[[dict[str, Any]], str],
    max_tokens: int = 5000,
) -> tuple[dict[str, Any], str, str, dict[str, Any], int]:
    started = time.perf_counter()

    try:
        content, usage = await llm_gateway.chat(
            messages,
            temperature=0.8,
            max_tokens=max_tokens,
            json_mode=True,
        )
    except ModelNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        record_model_trace(
            project_id=project_id,
            agent_name=agent_name,
            prompt_version=prompt_version,
            messages=messages,
            latency_ms=latency_ms,
            status="error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=f"模型生成失败：{exc}") from exc

    latency_ms = int((time.perf_counter() - started) * 1000)

    try:
        data = OutlineAgent.parse_json(content)
        markdown = renderer(data)
    except OutlineParseError as exc:
        record_model_trace(
            project_id=project_id,
            agent_name=agent_name,
            prompt_version=prompt_version,
            messages=messages,
            response_content=content,
            latency_ms=latency_ms,
            status="parse_error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return data, markdown, content, usage, latency_ms


def create_outline_version(
    session: Session,
    *,
    project_id: str,
    level: str,
    title: str,
    markdown: str,
    data: dict[str, Any],
    prompt_version: str,
) -> Outline:
    latest = get_latest_outline(session, project_id, level)
    version_no = (latest.version_no + 1) if latest else 1

    outline = Outline(
        project_id=project_id,
        level=level,
        version_no=version_no,
        title=title[:200],
        content_md=markdown,
        structured_json=json.dumps(data, ensure_ascii=False),
        status="draft",
        locked=False,
        source="ai",
        prompt_version=prompt_version,
        model_name=settings.default_model,
    )
    session.add(outline)
    return outline


def record_success(
    *,
    project_id: str,
    agent_name: str,
    prompt_version: str,
    messages: list[dict[str, str]],
    content: str,
    usage: dict[str, Any],
    latency_ms: int,
) -> None:
    record_model_trace(
        project_id=project_id,
        agent_name=agent_name,
        prompt_version=prompt_version,
        messages=messages,
        response_content=content,
        usage=usage,
        latency_ms=latency_ms,
        status="success",
    )


def build_chapter_summary(item: dict[str, Any]) -> str:
    parts: list[str] = []
    labels = [
        ("goal", "目标"),
        ("conflict", "冲突"),
        ("summary", "摘要"),
        ("hook", "钩子"),
    ]
    for key, label in labels:
        value = item.get(key)
        if value:
            parts.append(f"{label}：{value}")
    return "\n".join(parts)[:4000]


@router.get("/project/{project_id}", response_model=list[OutlineRead])
def list_outlines(
    project_id: str,
    level: str = Query(default="L1"),
    session: Session = Depends(get_session),
):
    statement = select(Outline).where(Outline.project_id == project_id)
    if level != "ALL":
        statement = statement.where(Outline.level == level)
    statement = statement.order_by(Outline.level.asc(), desc(Outline.version_no))
    return session.exec(statement).all()


@router.get("/{outline_id}", response_model=OutlineRead)
def get_outline(outline_id: str, session: Session = Depends(get_session)):
    outline = session.get(Outline, outline_id)
    if not outline:
        raise HTTPException(status_code=404, detail="大纲版本不存在")
    return outline


@router.post(
    "/project/{project_id}/generate-l1",
    response_model=OutlineRead,
    status_code=201,
)
async def generate_l1_outline(
    project_id: str,
    payload: OutlineGenerateRequest,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    messages = OutlineAgent.build_l1_messages(project, payload.instruction)
    data, markdown, content, usage, latency = await generate_structured_outline(
        project_id=project_id,
        messages=messages,
        agent_name=OutlineAgent.name,
        prompt_version=OutlineAgent.prompt_version,
        renderer=OutlineAgent.render_markdown,
        max_tokens=5000,
    )

    outline = create_outline_version(
        session,
        project_id=project_id,
        level="L1",
        title=str(data.get("title") or project.title),
        markdown=markdown,
        data=data,
        prompt_version=OutlineAgent.prompt_version,
    )

    if project.current_stage in {"setup", "outline_l1"}:
        project.current_stage = "outline_l1"
        project.updated_at = datetime.now(timezone.utc)
        session.add(project)

    session.commit()
    session.refresh(outline)

    record_success(
        project_id=project_id,
        agent_name=OutlineAgent.name,
        prompt_version=OutlineAgent.prompt_version,
        messages=messages,
        content=content,
        usage=usage,
        latency_ms=latency,
    )
    return outline


@router.post(
    "/project/{project_id}/generate-l2",
    response_model=OutlineRead,
    status_code=201,
)
async def generate_l2_outline(
    project_id: str,
    payload: OutlineGenerateRequest,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    l1 = require_approved(get_latest_outline(session, project_id, "L1"), "L1 总纲")
    messages = PlanningAgent.build_l2_messages(
        project,
        l1.content_md or "",
        payload.instruction,
        volume_goal_context=inspiration_service.build_project_volume_goals_context(
            session, project_id
        ),
    )

    data, markdown, content, usage, latency = await generate_structured_outline(
        project_id=project_id,
        messages=messages,
        agent_name=PlanningAgent.l2_name,
        prompt_version=PlanningAgent.l2_prompt_version,
        renderer=PlanningAgent.render_l2_markdown,
        max_tokens=5000,
    )

    outline = create_outline_version(
        session,
        project_id=project_id,
        level="L2",
        title=str(data.get("volume_title") or "第一卷"),
        markdown=markdown,
        data=data,
        prompt_version=PlanningAgent.l2_prompt_version,
    )

    project.current_stage = "outline_l2"
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)

    session.commit()
    session.refresh(outline)

    record_success(
        project_id=project_id,
        agent_name=PlanningAgent.l2_name,
        prompt_version=PlanningAgent.l2_prompt_version,
        messages=messages,
        content=content,
        usage=usage,
        latency_ms=latency,
    )
    return outline


@router.post(
    "/project/{project_id}/generate-chapter-plan",
    response_model=ChapterPlanGenerateResponse,
    status_code=201,
)
async def generate_chapter_plan(
    project_id: str,
    payload: ChapterPlanGenerateRequest,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    l1 = require_approved(get_latest_outline(session, project_id, "L1"), "L1 总纲")
    l2 = require_approved(get_latest_outline(session, project_id, "L2"), "L2 卷纲")

    messages = PlanningAgent.build_chapter_plan_messages(
        project,
        l1.content_md or "",
        l2.content_md or "",
        payload.chapter_count,
        payload.instruction,
        volume_goal_context=inspiration_service.build_project_volume_goals_context(
            session, project_id
        ),
    )

    data, markdown, content, usage, latency = await generate_structured_outline(
        project_id=project_id,
        messages=messages,
        agent_name=PlanningAgent.plan_name,
        prompt_version=PlanningAgent.plan_prompt_version,
        renderer=PlanningAgent.render_chapter_plan_markdown,
        max_tokens=9000,
    )

    outline = create_outline_version(
        session,
        project_id=project_id,
        level="CHAPTER_PLAN",
        title=f"前 {payload.chapter_count} 章规划",
        markdown=markdown,
        data=data,
        prompt_version=PlanningAgent.plan_prompt_version,
    )

    chapters_data = data.get("chapters") if isinstance(data.get("chapters"), list) else []
    if not chapters_data:
        raise HTTPException(status_code=502, detail="章节规划结果中缺少 chapters 数组")

    created = 0
    updated = 0
    skipped = 0

    for index, item in enumerate(chapters_data, start=1):
        chapter_data = item if isinstance(item, dict) else {}
        chapter_no = index
        title = str(chapter_data.get("title") or f"第 {chapter_no} 章")[:200]
        summary = build_chapter_summary(chapter_data)

        existing = session.exec(
            select(Chapter).where(
                Chapter.project_id == project_id,
                Chapter.chapter_no == chapter_no,
            )
        ).first()

        if existing:
            has_written_content = bool(
                existing.current_version_id or existing.locked or (existing.word_count or 0) > 0
            )
            if has_written_content:
                skipped += 1
                continue

            existing.title = title
            existing.summary = summary
            existing.status = "planned"
            existing.updated_at = datetime.now(timezone.utc)
            session.add(existing)
            updated += 1
        else:
            chapter = Chapter(
                project_id=project_id,
                chapter_no=chapter_no,
                title=title,
                summary=summary,
                status="planned",
            )
            session.add(chapter)
            created += 1

    project.current_stage = "chapter_plan"
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)

    session.commit()
    session.refresh(outline)

    record_success(
        project_id=project_id,
        agent_name=PlanningAgent.plan_name,
        prompt_version=PlanningAgent.plan_prompt_version,
        messages=messages,
        content=content,
        usage=usage,
        latency_ms=latency,
    )

    return ChapterPlanGenerateResponse(
        outline=OutlineRead.model_validate(outline),
        created=created,
        updated=updated,
        skipped=skipped,
    )


@router.patch("/{outline_id}", response_model=OutlineRead)
def update_outline(
    outline_id: str,
    payload: OutlineUpdate,
    session: Session = Depends(get_session),
):
    outline = session.get(Outline, outline_id)
    if not outline:
        raise HTTPException(status_code=404, detail="大纲版本不存在")
    if outline.locked:
        raise HTTPException(status_code=409, detail="大纲已批准锁定；如需修改请重新生成或创建修订版本。")

    if payload.title is not None:
        outline.title = payload.title[:200]
    if payload.content_md is not None:
        outline.content_md = payload.content_md
    outline.status = "draft"

    session.add(outline)
    session.commit()
    session.refresh(outline)
    return outline


@router.post("/{outline_id}/approve", response_model=OutlineRead)
def approve_outline(outline_id: str, session: Session = Depends(get_session)):
    outline = session.get(Outline, outline_id)
    if not outline:
        raise HTTPException(status_code=404, detail="大纲版本不存在")

    outline.status = "approved"
    outline.locked = True

    project = session.get(Project, outline.project_id)
    if project:
        if outline.level == "CHAPTER_PLAN":
            project.current_stage = "writing"
        project.updated_at = datetime.now(timezone.utc)
        session.add(project)

    session.add(outline)
    session.commit()
    session.refresh(outline)
    return outline
