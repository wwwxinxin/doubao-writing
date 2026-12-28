from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlmodel import Session, desc, select
from urllib.parse import quote

from app.database import get_session
from app.models import Chapter, FactEvent, Job, Project
from app.schemas import (
    ContinuityOverviewRead,
    FactManualCreateRequest,
    FactRead,
    FactUpdateRequest,
    ForeshadowManualCreateRequest,
    JobRead,
)
from pydantic import BaseModel, Field
from app.services import (
    export_service,
    fact_batch_service,
    fact_extraction_service,
    fact_service,
    job_service,
    knowledge_service,
    ledger_gc_service,
)

router = APIRouter(tags=["facts"])


class KnowledgeManualCreateRequest(BaseModel):
    knower: str = Field(min_length=1, max_length=100)
    state: str = Field(default="knows", max_length=32)
    title: str = Field(min_length=1, max_length=200)
    knowledge_key: str | None = Field(default=None, max_length=120)
    content: str | None = Field(default=None, max_length=2000)
    chapter_id: str | None = None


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


@router.get("/projects/{project_id}/facts/export")
def export_project_facts(
    project_id: str,
    status: str | None = Query(default=None, pattern="^(proposed|confirmed|rejected|archived)$"),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    content = export_service.build_fact_ledger_markdown(session, project, status)
    filename = export_service.safe_export_filename(
        f"{project.title}_事实账本", "md"
    )
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": disposition},
    )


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


@router.get("/projects/{project_id}/knowledge")
def get_project_knowledge(
    project_id: str,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return knowledge_service.build_knowledge_panel(session, project_id)


@router.post("/projects/{project_id}/knowledge", status_code=201)
def create_project_knowledge(
    project_id: str,
    payload: KnowledgeManualCreateRequest,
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
        knowledge_service.create_manual_knowledge(
            session,
            project_id=project_id,
            knower=payload.knower,
            state=payload.state,
            title=payload.title,
            knowledge_key=payload.knowledge_key,
            content=payload.content,
            chapter_id=chapter_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return knowledge_service.build_knowledge_panel(session, project_id)


@router.get(
    "/projects/{project_id}/continuity/overview",
    response_model=ContinuityOverviewRead,
)
def get_continuity_overview(
    project_id: str,
    session: Session = Depends(get_session),
):
    return fact_service.build_continuity_overview(session, project_id)


@router.get("/projects/{project_id}/foreshadows")
def get_project_foreshadows(
    project_id: str,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return fact_service.build_foreshadow_tracker(session, project_id)


@router.post("/projects/{project_id}/foreshadows", status_code=201)
def create_project_foreshadow(
    project_id: str,
    payload: ForeshadowManualCreateRequest,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    try:
        fact_service.create_manual_foreshadow_event(
            session,
            project_id=project_id,
            title=payload.title,
            operation=payload.operation,
            content=payload.content,
            chapter_id=payload.chapter_id,
            target_key=payload.target_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return fact_service.build_foreshadow_tracker(session, project_id)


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

    try:
        await fact_extraction_service.extract_and_persist_chapter_facts(
            session, chapter
        )
    except fact_extraction_service.FactExtractionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    chapter_facts = session.exec(
        select(FactEvent)
        .where(FactEvent.chapter_id == chapter.id)
        .order_by(desc(FactEvent.created_at))
    ).all()
    return [fact_service.fact_to_dict(item) for item in chapter_facts]


@router.post(
    "/projects/{project_id}/facts/extract-batch",
    response_model=JobRead,
    status_code=202,
)
def start_batch_extract_facts(
    project_id: str,
    background_tasks: BackgroundTasks,
    overwrite: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=200),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    active_job = session.exec(
        select(Job).where(
            Job.project_id == project_id,
            Job.job_type == fact_batch_service.BATCH_FACT_JOB_TYPE,
            Job.status.in_(["queued", "running"]),
        )
    ).first()
    if active_job is not None:
        raise HTTPException(status_code=409, detail="该项目已有正在执行的批量事实提取任务")

    job = job_service.create_job(
        session,
        project_id=project_id,
        job_type=fact_batch_service.BATCH_FACT_JOB_TYPE,
        input_data={"overwrite": overwrite, "limit": limit},
        max_attempts=1,
    )
    background_tasks.add_task(fact_batch_service.run_batch_fact_job, job.id)
    return job


class LedgerGCApplyRequest(BaseModel):
    actions: list[str] = Field(default_factory=list)
    stale_gap: int = Field(default=ledger_gc_service.DEFAULT_INACTIVE_GAP, ge=1, le=100)


@router.get("/projects/{project_id}/ledger-gc/preview")
def preview_ledger_gc(
    project_id: str,
    stale_gap: int = Query(default=ledger_gc_service.DEFAULT_INACTIVE_GAP, ge=1, le=100),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return ledger_gc_service.preview_gc(session, project_id, stale_gap=stale_gap)


@router.post("/projects/{project_id}/ledger-gc/apply")
def apply_ledger_gc(
    project_id: str,
    payload: LedgerGCApplyRequest,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    try:
        return ledger_gc_service.apply_gc(
            session,
            project_id,
            payload.actions,
            stale_gap=payload.stale_gap,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/facts/{fact_id}/archive", response_model=FactRead)
def archive_fact(
    fact_id: str,
    session: Session = Depends(get_session),
):
    fact = session.get(FactEvent, fact_id)
    if not fact:
        raise HTTPException(status_code=404, detail="事实不存在")
    fact = fact_service.set_fact_status(session, fact, "archived")
    return fact_service.fact_to_dict(fact)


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
