from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlmodel import Session, desc, select

from app.database import get_session
from app.models import Chapter, Job, Project
from app.schemas import JobRead
from app.services import blueprint_service, job_service

router = APIRouter(tags=["jobs"])

JOB_RUNNERS = {
    "blueprint_generate": blueprint_service.run_blueprint_job,
}

RETRYABLE_BLUEPRINT_STATUSES = {"empty", "generating"}


@router.get("", response_model=list[JobRead])
def list_jobs(
    project_id: str | None = None,
    chapter_id: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    session: Session = Depends(get_session),
) -> list[Job]:
    statement = select(Job)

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
