from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, desc, select

from app.models import Job, utcnow


def create_job(
    session: Session,
    *,
    project_id: str,
    job_type: str,
    chapter_id: str | None = None,
    input_data: dict[str, Any] | None = None,
) -> Job:
    job = Job(
        project_id=project_id,
        chapter_id=chapter_id,
        job_type=job_type,
        status="queued",
        progress=0,
        stage_message="任务已创建，等待执行",
        input_json=json.dumps(input_data or {}, ensure_ascii=False),
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def get_active_chapter_job(
    session: Session,
    chapter_id: str,
    job_type: str,
) -> Job | None:
    statement = (
        select(Job)
        .where(
            Job.chapter_id == chapter_id,
            Job.job_type == job_type,
            Job.status.in_(["queued", "running"]),
        )
        .order_by(desc(Job.created_at))
    )
    return session.exec(statement).first()


def mark_running(session: Session, job: Job, message: str = "正在执行") -> None:
    job.status = "running"
    job.progress = max(job.progress, 5)
    job.stage_message = message
    job.attempts += 1
    job.started_at = job.started_at or utcnow()
    session.add(job)
    session.commit()


def mark_progress(session: Session, job: Job, progress: int, message: str) -> None:
    job.progress = progress
    job.stage_message = message
    session.add(job)
    session.commit()


def mark_succeeded(
    session: Session,
    job: Job,
    result: dict[str, Any],
    message: str = "执行完成",
) -> None:
    job.status = "succeeded"
    job.progress = 100
    job.stage_message = message
    job.result_json = json.dumps(result, ensure_ascii=False)
    job.finished_at = datetime.now(timezone.utc)
    job.error_code = None
    job.error_message = None
    session.add(job)
    session.commit()


def mark_failed(session: Session, job: Job, error: Exception | str, code: str = "JOB_FAILED") -> None:
    message = str(error)
    job.status = "failed"
    job.progress = 100
    job.stage_message = "执行失败"
    job.error_code = code
    job.error_message = message[:4000]
    job.finished_at = datetime.now(timezone.utc)
    session.add(job)
    session.commit()
