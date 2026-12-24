from __future__ import annotations

import json
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, desc, select

from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.config import settings
from app.database import get_session
from app.llm.gateway import ModelNotConfiguredError, llm_gateway
from app.models import Outline, Project
from app.schemas import (
    OutlineGenerateRequest,
    OutlineRead,
    OutlineUpdate,
)
from app.services.trace_service import record_model_trace

router = APIRouter()


@router.get("/project/{project_id}", response_model=list[OutlineRead])
def list_outlines(
    project_id: str,
    level: str = Query(default="L1"),
    session: Session = Depends(get_session),
):
    statement = (
        select(Outline)
        .where(Outline.project_id == project_id, Outline.level == level)
        .order_by(desc(Outline.version_no))
    )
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
    started = time.perf_counter()

    try:
        content, usage = await llm_gateway.chat(
            messages,
            temperature=0.8,
            max_tokens=5000,
            json_mode=True,
        )
    except ModelNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        record_model_trace(
            project_id=project_id,
            agent_name=OutlineAgent.name,
            prompt_version=OutlineAgent.prompt_version,
            messages=messages,
            latency_ms=latency_ms,
            status="error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=f"大纲生成失败：{exc}") from exc

    latency_ms = int((time.perf_counter() - started) * 1000)

    try:
        data = OutlineAgent.parse_json(content)
        markdown = OutlineAgent.render_markdown(data)
    except OutlineParseError as exc:
        record_model_trace(
            project_id=project_id,
            agent_name=OutlineAgent.name,
            prompt_version=OutlineAgent.prompt_version,
            messages=messages,
            response_content=content,
            latency_ms=latency_ms,
            status="parse_error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    latest = session.exec(
        select(Outline)
        .where(Outline.project_id == project_id, Outline.level == "L1")
        .order_by(desc(Outline.version_no))
    ).first()
    version_no = (latest.version_no + 1) if latest else 1

    title = str(data.get("title") or project.title)[:200]
    outline = Outline(
        project_id=project_id,
        level="L1",
        version_no=version_no,
        title=title,
        content_md=markdown,
        structured_json=json.dumps(data, ensure_ascii=False),
        status="draft",
        locked=False,
        source="ai",
        prompt_version=OutlineAgent.prompt_version,
        model_name=settings.default_model,
    )

    if project.current_stage in {"setup", "outline_l1"}:
        project.current_stage = "outline_l1"
        project.updated_at = datetime.now(timezone.utc)

    session.add(outline)
    session.add(project)
    session.commit()
    session.refresh(outline)

    record_model_trace(
        project_id=project_id,
        agent_name=OutlineAgent.name,
        prompt_version=OutlineAgent.prompt_version,
        messages=messages,
        response_content=content,
        usage=usage,
        latency_ms=latency_ms,
        status="success",
    )

    return outline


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
    if project and project.current_stage == "outline_l1":
        # L1 批准后，下一阶段是 L2/章节规划；状态值先保留为 outline_l1，
        # 等章节规划功能落地后再推进到 outline_l2。
        project.updated_at = datetime.now(timezone.utc)
        session.add(project)

    session.add(outline)
    session.commit()
    session.refresh(outline)
    return outline
