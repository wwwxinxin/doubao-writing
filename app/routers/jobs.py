from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlmodel import Session, desc, select

from app.database import engine, get_session
from app.models import Chapter, Job, Project
from app.schemas import JobRead
from app.services import (
    batch_recap_service,
    blueprint_service,
    fact_batch_service,
    job_control,
    job_service,
    reverse_analysis_service,
)

router = APIRouter(tags=["jobs"])

JOB_RUNNERS = {
    "blueprint_generate": blueprint_service.run_blueprint_job,
}

RETRYABLE_BLUEPRINT_STATUSES = {"empty", "generating"}


@router.post("/reap-stale")
def reap_stale_jobs(session: Session = Depends(get_session)):
    """手动触发一次任务兜底回收，便于排查与测试。"""
    return job_service.reap_stale_jobs(session)


@router.get("", response_model=list[JobRead])
def list_jobs(
    project_id: str | None = None,
    chapter_id: str | None = None,
    job_type: str | None = None,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    session: Session = Depends(get_session),
) -> list[Job]:
    statement = select(Job)

    if job_type:
        statement = statement.where(Job.job_type == job_type)
    if status:
        statement = statement.where(Job.status == status)

    if chapter_id:
        chapter = session.get(Chapter, chapter_id)
        if chapter is None:
            raise HTTPException(status_code=404, detail="章节不存在")
        if project_id and chapter.project_id != project_id:
            raise HTTPException(status_code=400, detail="章节与项目不匹配")
        statement = statement.where(Job.chapter_id == chapter_id)
        project_id = chapter.project_id

    if project_id:
        project = session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        statement = statement.where(Job.project_id == project_id)

    statement = statement.order_by(desc(Job.created_at)).limit(limit)
    return list(session.exec(statement).all())


@router.get("/{job_id}", response_model=JobRead)
def get_job(job_id: str, session: Session = Depends(get_session)) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


@router.get("/{job_id}/events")
async def stream_job_events(
    job_id: str,
    request: Request,
    after_sequence: int = Query(default=0, ge=0),
):
    with Session(engine) as check_session:
        if check_session.get(Job, job_id) is None:
            raise HTTPException(status_code=404, detail="任务不存在")

    header_sequence = request.headers.get("last-event-id", "").strip()
    if header_sequence.isdigit():
        after_sequence = max(after_sequence, int(header_sequence))

    async def event_generator():
        last_sequence = after_sequence
        terminal_statuses = {"succeeded", "failed", "cancelled"}

        while True:
            if await request.is_disconnected():
                break

            terminal = False
            with Session(engine) as event_session:
                job = event_session.get(Job, job_id)
                if job is None:
                    yield (
                        "event: error\n"
                        'data: {"detail":"任务不存在"}\n\n'
                    )
                    break

                events = job_service.list_events(
                    event_session, job_id, last_sequence
                )
                for event in events:
                    last_sequence = event.sequence
                    yield (
                        f"id: {event.sequence}\n"
                        f"event: {event.event_type}\n"
                        f"data: {event.data_json}\n\n"
                    )

                terminal = job.status in terminal_statuses
                terminal_payload = {
                    "status": job.status,
                    "stage_message": job.stage_message,
                    "error_message": job.error_message,
                }

            if terminal:
                yield (
                    "event: end\n"
                    f"data: {json.dumps(terminal_payload, ensure_ascii=False)}\n\n"
                )
                break

            await asyncio.sleep(0.7)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{job_id}/event-records")
def list_job_event_records(
    job_id: str,
    after_sequence: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
):
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    events = job_service.list_events(session, job_id, after_sequence)
    return [
        {
            "id": event.id,
            "sequence": event.sequence,
            "event_type": event.event_type,
            "data": json.loads(event.data_json or "{}"),
            "created_at": event.created_at,
        }
        for event in events
    ]


@router.get("/{job_id}/checkpoint")
def get_job_checkpoint(job_id: str, session: Session = Depends(get_session)):
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    checkpoint = job_service.get_generation_checkpoint(job)
    if checkpoint is None:
        raise HTTPException(status_code=404, detail="该任务没有可恢复的生成片段")

    return {
        "job_id": job.id,
        "chapter_id": job.chapter_id,
        "job_type": job.job_type,
        "status": job.status,
        **checkpoint,
    }


@router.delete("/{job_id}/checkpoint", response_model=JobRead)
def delete_job_checkpoint(job_id: str, session: Session = Depends(get_session)) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job.status not in {"failed", "cancelled"}:
        raise HTTPException(
            status_code=409,
            detail="只能丢弃失败、取消或服务中断任务保留的片段",
        )
    if not job_service.clear_generation_checkpoint(session, job):
        raise HTTPException(status_code=404, detail="该任务没有可丢弃的生成片段")

    job_service.append_event(session, job, "checkpoint_discarded", {})
    session.refresh(job)
    return job


@router.post("/{job_id}/retry", response_model=JobRead, status_code=202)
def retry_job(
    job_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job.status != "failed":
        raise HTTPException(status_code=409, detail="只有失败任务可以重试")

    runner = JOB_RUNNERS.get(job.job_type)
    if runner is None:
        raise HTTPException(status_code=400, detail=f"暂不支持重试任务类型：{job.job_type}")

    active_job = job_service.get_active_chapter_job(
        session, job.chapter_id, job.job_type
    ) if job.chapter_id else None
    if active_job is not None:
        raise HTTPException(status_code=409, detail="该章节已有正在执行的同类任务")

    chapter = None
    if job.chapter_id:
        chapter = session.get(Chapter, job.chapter_id)
        if chapter is None:
            raise HTTPException(status_code=404, detail="章节不存在")

    if job.job_type == "blueprint_generate":
        if chapter is None:
            raise HTTPException(status_code=404, detail="蓝图任务缺少章节")
        if chapter.blueprint_status not in RETRYABLE_BLUEPRINT_STATUSES:
            raise HTTPException(
                status_code=409,
                detail="蓝图已被编辑、保存或批准；为避免覆盖当前内容，请重新生成蓝图",
            )

        chapter.blueprint_status = "generating"
        if chapter.status in {
            "planned",
            "blueprint_waiting_user",
            "ready_for_draft",
        }:
            chapter.status = "blueprint_generating"
        session.add(chapter)
        session.commit()

    try:
        job = job_service.reset_for_retry(session, job)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    background_tasks.add_task(runner, job.id)
    return job


@router.post("/{job_id}/cancel", response_model=JobRead)
def cancel_job(job_id: str, session: Session = Depends(get_session)) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    if job.status == "running":
        cancellable_batch_types = {
            batch_recap_service.BATCH_RECAP_JOB_TYPE,
            fact_batch_service.BATCH_FACT_JOB_TYPE,
            reverse_analysis_service.REVERSE_ANALYSIS_JOB_TYPE,
        }
        if job.job_type in cancellable_batch_types:
            if job_control.request_cancel(job.id):
                job.stage_message = (
                    "正在停止，将在当前步骤结束后退出"
                    if job.job_type == reverse_analysis_service.REVERSE_ANALYSIS_JOB_TYPE
                    else "正在停止，将在当前章节结束后退出"
                )
                session.add(job)
                session.commit()
                session.refresh(job)
                return job
            raise HTTPException(
                status_code=409,
                detail="批量任务执行器未在当前进程中运行，可能已因服务重启中断",
            )

        raise HTTPException(
            status_code=409,
            detail="任务已开始执行，当前版本不强制中断模型请求；请等待本次执行结束",
        )

    try:
        job = job_service.mark_cancelled(session, job)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    if job.job_type == "blueprint_generate" and job.chapter_id:
        chapter = session.get(Chapter, job.chapter_id)
        if chapter is not None:
            try:
                input_data = json.loads(job.input_json or "{}")
            except json.JSONDecodeError:
                input_data = {}

            previous_blueprint_status = input_data.get("previous_blueprint_status")
            if previous_blueprint_status:
                chapter.blueprint_status = previous_blueprint_status
            elif chapter.blueprint_json and chapter.blueprint_json != "{}":
                chapter.blueprint_status = "draft"
            else:
                chapter.blueprint_status = "empty"

            previous_chapter_status = input_data.get("previous_chapter_status")
            if previous_chapter_status:
                chapter.status = previous_chapter_status
            elif chapter.status == "blueprint_generating":
                chapter.status = (
                    "blueprint_waiting_user"
                    if chapter.blueprint_status != "empty"
                    else "planned"
                )

            session.add(chapter)
            session.commit()

    return job
