from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_
from sqlmodel import Session, desc, select

from app.models import Chapter, Job, JobEvent, utcnow

BLUEPRINT_GENERATE_JOB_TYPE = "blueprint_generate"
MAX_CHECKPOINT_CONTENT_CHARS = 200_000
_RESTORABLE_BLUEPRINT_STATUSES = {"empty", "draft", "approved"}
_RESTORABLE_CHAPTER_STATUSES = {
    "planned",
    "blueprint_waiting_user",
    "ready_for_draft",
    "draft_ready",
}


def create_job(
    session: Session,
    *,
    project_id: str,
    job_type: str,
    chapter_id: str | None = None,
    input_data: dict[str, Any] | None = None,
    max_attempts: int = 3,
) -> Job:
    job = Job(
        project_id=project_id,
        chapter_id=chapter_id,
        job_type=job_type,
        status="queued",
        progress=0,
        stage_message="任务已创建，等待执行",
        input_json=json.dumps(input_data or {}, ensure_ascii=False, default=str),
        max_attempts=max_attempts,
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
    job.result_json = json.dumps(result, ensure_ascii=False, default=str)
    job.checkpoint_json = "{}"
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


def reset_for_retry(session: Session, job: Job) -> Job:
    if job.status != "failed":
        raise ValueError("只有失败任务可以重试")

    job.status = "queued"
    job.progress = 0
    job.stage_message = "失败后重新排队"
    job.error_code = None
    job.error_message = None
    job.result_json = "{}"
    job.checkpoint_json = "{}"
    job.started_at = None
    job.finished_at = None
    job.lease_owner = None
    job.lease_until = None
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def mark_cancelled(session: Session, job: Job, message: str = "任务已取消") -> Job:
    if job.status not in {"queued", "running"}:
        raise ValueError("只有排队中或执行中的任务可以取消")

    job.status = "cancelled"
    job.progress = 100
    job.stage_message = message
    job.finished_at = datetime.now(timezone.utc)
    job.lease_owner = None
    job.lease_until = None
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def set_generation_checkpoint(
    job: Job,
    content: str,
    phase: str = "streaming",
) -> bool:
    """把最近的生成片段写入 Job 检查点；调用方负责最终 commit。"""
    text = content or ""
    if not text.strip():
        return False

    truncated = text[-MAX_CHECKPOINT_CONTENT_CHARS:]
    job.checkpoint_json = json.dumps(
        {
            "content": truncated,
            "phase": phase,
            "length": len(text),
            "truncated": len(text) > len(truncated),
            "updated_at": utcnow().isoformat(),
        },
        ensure_ascii=False,
    )
    return True


def save_generation_checkpoint(
    session: Session,
    job: Job,
    content: str,
    phase: str = "streaming",
) -> bool:
    changed = set_generation_checkpoint(job, content, phase)
    if changed:
        session.add(job)
        session.commit()
    return changed


def get_generation_checkpoint(job: Job) -> dict[str, Any] | None:
    try:
        data = json.loads(job.checkpoint_json or "{}")
    except (json.JSONDecodeError, TypeError):
        return None

    content = str(data.get("content") or "")
    if not content.strip():
        return None
    return data


def clear_generation_checkpoint(session: Session, job: Job) -> bool:
    if get_generation_checkpoint(job) is None:
        return False
    job.checkpoint_json = "{}"
    session.add(job)
    session.commit()
    return True


def append_event(
    session: Session,
    job: Job,
    event_type: str,
    data: dict[str, Any] | None = None,
) -> JobEvent:
    last_sequence = session.exec(
        select(func.max(JobEvent.sequence)).where(JobEvent.job_id == job.id)
    ).first()
    sequence = int(last_sequence or 0) + 1

    event = JobEvent(
        job_id=job.id,
        project_id=job.project_id,
        sequence=sequence,
        event_type=event_type,
        data_json=json.dumps(data or {}, ensure_ascii=False, default=str),
    )
    session.add(event)
    session.commit()
    session.refresh(event)
    return event


def list_events(
    session: Session,
    job_id: str,
    after_sequence: int = 0,
) -> list[JobEvent]:
    return list(
        session.exec(
            select(JobEvent)
            .where(
                JobEvent.job_id == job_id,
                JobEvent.sequence > after_sequence,
            )
            .order_by(JobEvent.sequence.asc())
        ).all()
    )


def _fallback_blueprint_status(chapter: Chapter) -> str:
    if chapter.blueprint_json and chapter.blueprint_json != "{}":
        return "draft"
    return "empty"


def _fallback_blueprint_chapter_status(chapter: Chapter) -> str:
    if chapter.current_version_id:
        return "draft_ready"
    if chapter.blueprint_status == "approved":
        return "ready_for_draft"
    if chapter.blueprint_status != "empty":
        return "blueprint_waiting_user"
    return "planned"


def _restore_interrupted_blueprint_chapter(
    session: Session,
    job: Job,
) -> bool:
    """把蓝图任务遗留的 generating 状态恢复到任务发起前，避免界面永久转圈。"""
    if job.job_type != BLUEPRINT_GENERATE_JOB_TYPE or not job.chapter_id:
        return False

    chapter = session.get(Chapter, job.chapter_id)
    if chapter is None or chapter.blueprint_status != "generating":
        return False

    try:
        input_data = json.loads(job.input_json or "{}")
    except json.JSONDecodeError:
        input_data = {}

    previous_blueprint_status = input_data.get("previous_blueprint_status")
    if previous_blueprint_status in _RESTORABLE_BLUEPRINT_STATUSES:
        chapter.blueprint_status = previous_blueprint_status
    else:
        chapter.blueprint_status = _fallback_blueprint_status(chapter)

    previous_chapter_status = input_data.get("previous_chapter_status")
    if previous_chapter_status in _RESTORABLE_CHAPTER_STATUSES:
        chapter.status = previous_chapter_status
    elif chapter.status == "blueprint_generating":
        chapter.status = _fallback_blueprint_chapter_status(chapter)

    session.add(chapter)
    return True


def recover_interrupted_blueprint_chapters(session: Session) -> int:
    """恢复没有对应活动 Job 的孤儿“蓝图生成中”章节状态。"""
    statement = select(Chapter).where(
        or_(
            Chapter.blueprint_status == "generating",
            Chapter.status == "blueprint_generating",
        )
    )
    chapters = list(session.exec(statement).all())
    recovered = 0

    for chapter in chapters:
        active_job = get_active_chapter_job(
            session, chapter.id, BLUEPRINT_GENERATE_JOB_TYPE
        )
        if active_job is not None:
            continue

        changed = False
        if chapter.blueprint_status == "generating":
            chapter.blueprint_status = _fallback_blueprint_status(chapter)
            changed = True

        if chapter.status == "blueprint_generating":
            chapter.status = _fallback_blueprint_chapter_status(chapter)
            changed = True

        if changed:
            session.add(chapter)
            recovered += 1

    if recovered:
        session.commit()
    return recovered


def mark_interrupted_jobs(session: Session) -> int:
    """将上一进程遗留的未完成任务标记为失败，避免任务永久停在执行中。"""
    statement = select(Job).where(Job.status.in_(["queued", "running"]))
    jobs = list(session.exec(statement).all())
    finished_at = datetime.now(timezone.utc)

    for job in jobs:
        chapter_state_restored = _restore_interrupted_blueprint_chapter(session, job)

        job.status = "failed"
        job.progress = 100
        job.stage_message = "服务重启，任务中断"
        job.error_code = "SERVER_RESTARTED"
        job.error_message = "服务重启或进程退出，未完成的生成任务不会自动续跑。"
        job.finished_at = finished_at
        job.lease_owner = None
        job.lease_until = None
        session.add(job)

        append_event(
            session,
            job,
            "error",
            {
                "code": "SERVER_RESTARTED",
                "message": job.error_message,
                "job_type": job.job_type,
                "chapter_state_restored": chapter_state_restored,
                "recovery_hint": (
                    "蓝图生成已中断，可重新发起生成。"
                    if job.job_type == BLUEPRINT_GENERATE_JOB_TYPE
                    else "可使用本地草稿恢复，或重新发起生成。"
                ),
            },
        )

    if jobs:
        session.commit()
    return len(jobs)
