from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, desc, select

from app.agents.fact_agent import FactAgent
from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.database import get_session
from app.llm.gateway import llm_gateway
from app.models import Chapter, FactEvent, Project
from app.schemas import (
    ContinuityOverviewRead,
    FactManualCreateRequest,
    FactRead,
    FactUpdateRequest,
)
from app.services import fact_service, review_service
from app.services.trace_service import record_model_trace

router = APIRouter(tags=["facts"])


@router.get("/projects/{project_id}/facts", response_model=list[FactRead])
def list_project_facts(
    project_id: str,
    status: str | None = Query(default=None),
    session: Session = Depends(get_session),
):
    statement = select(FactEvent).where(FactEvent.project_id == project_id)
    if status:
        statement = statement.where(FactEvent.status == status)
    statement = statement.order_by(desc(FactEvent.created_at)).limit(300)
    facts = session.exec(statement).all()
    return [fact_service.fact_to_dict(item) for item in facts]


@router.post("/projects/{project_id}/facts", response_model=FactRead, status_code=201)
def create_manual_project_fact(
    project_id: str,
    payload: FactManualCreateRequest,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    chapter_id = payload.chapter_id
    if chapter_id:
        chapter = session.get(Chapter, chapter_id)
        if chapter is None or chapter.project_id != project_id:
            raise HTTPException(status_code=400, detail="章节不属于当前项目")

    try:
        fact = fact_service.create_manual_fact(
            session,
            project_id=project_id,
            chapter_id=chapter_id,
            data=payload.model_dump(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return fact_service.fact_to_dict(fact)


@router.get(
    "/projects/{project_id}/continuity/overview",
    response_model=ContinuityOverviewRead,
)
def get_continuity_overview(
    project_id: str,
    session: Session = Depends(get_session),
):
    return fact_service.build_continuity_overview(session, project_id)


@router.get("/chapters/{chapter_id}/facts", response_model=list[FactRead])
def list_chapter_facts(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    facts = session.exec(
        select(FactEvent)
        .where(FactEvent.chapter_id == chapter_id)
        .order_by(desc(FactEvent.created_at))
    ).all()
    return [fact_service.fact_to_dict(item) for item in facts]


@router.post("/chapters/{chapter_id}/facts/extract", response_model=list[FactRead])
async def extract_chapter_facts(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    version = review_service.get_latest_content_version(session, chapter_id)
    content = (version.content_md or "").strip() if version else ""
    if not content:
        raise HTTPException(status_code=400, detail="当前章节没有可抽取事实的正文")

    messages = FactAgent.build_extract_messages(chapter, content)
    started = time.perf_counter()

    try:
        response_content, usage = await llm_gateway.chat(
            messages,
            temperature=0.15,
            max_tokens=3000,
            json_mode=True,
        )
    except Exception as exc:
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter.id,
            agent_name=FactAgent.name,
            prompt_version=FactAgent.prompt_version,
            messages=messages,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="failed",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=f"事实抽取失败：{exc}") from exc

    try:
        parsed = OutlineAgent.parse_json(response_content)
        events = fact_service.normalize_events(parsed.get("events", []))
    except (OutlineParseError, AttributeError) as exc:
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter.id,
            agent_name=FactAgent.name,
            prompt_version=FactAgent.prompt_version,
            messages=messages,
            response_content=response_content,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="parse_error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=f"事实结果解析失败：{exc}") from exc

    fact_service.create_facts(
        session,
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        chapter_version_id=version.id if version else None,
        events=events,
    )

    record_model_trace(
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        agent_name=FactAgent.name,
        prompt_version=FactAgent.prompt_version,
        messages=messages,
        response_content=response_content,
        usage=usage,
        latency_ms=int((time.perf_counter() - started) * 1000),
        status="success",
    )

    chapter_facts = session.exec(
        select(FactEvent)
        .where(FactEvent.chapter_id == chapter.id)
        .order_by(desc(FactEvent.created_at))
    ).all()
    return [fact_service.fact_to_dict(item) for item in chapter_facts]


@router.post("/facts/{fact_id}/confirm", response_model=FactRead)
def confirm_fact(
    fact_id: str,
    session: Session = Depends(get_session),
):
    fact = session.get(FactEvent, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="事实不存在")
    fact = fact_service.set_fact_status(session, fact, "confirmed")
    return fact_service.fact_to_dict(fact)


@router.post("/facts/{fact_id}/reject", response_model=FactRead)
def reject_fact(
    fact_id: str,
    session: Session = Depends(get_session),
):
    fact = session.get(FactEvent, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="事实不存在")
    fact = fact_service.set_fact_status(session, fact, "rejected")
    return fact_service.fact_to_dict(fact)


@router.patch("/facts/{fact_id}", response_model=FactRead)
def update_fact(
    fact_id: str,
    payload: FactUpdateRequest,
    session: Session = Depends(get_session),
):
    fact = session.get(FactEvent, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="事实不存在")

    data = payload.model_dump(exclude_unset=True)
    try:
        fact = fact_service.update_manual_fact(session, fact, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return fact_service.fact_to_dict(fact)


@router.delete("/facts/{fact_id}", status_code=204)
def delete_fact(
    fact_id: str,
    session: Session = Depends(get_session),
):
    fact = session.get(FactEvent, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="事实不存在")

    session.delete(fact)
    session.commit()
