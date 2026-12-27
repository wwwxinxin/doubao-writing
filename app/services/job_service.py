from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_
from sqlmodel import Session, desc, select

from app.models import Chapter, Job, JobEvent, utcnow

BLUEPRINT_GENERATE_JOB_TYPE = "blueprint_generate"
MAX_CHECKPOINT_CONTENT_CHARS = 200_000
JOB_LEASE_TTL_SECONDS = 90
JOB_STALE_QUEUED_TIMEOUT_SECONDS = 300
WATCHDOG_INTERVAL_SECONDS = 15
_ACTIVE_JOBS: dict[str, datetime] = {}
_ACTIVE_LOCK = threading.RLock()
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


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lease_owner() -> str:
    return f"pid:{os.getpid()}"


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _register_active(job: Job, now: datetime | None = None) -> None:
    base = now or _now()
    with _ACTIVE_LOCK:
        _ACTIVE_JOBS[job.id] = base
    job.lease_owner = _lease_owner()
    job.lease_until = base + timedelta(seconds=JOB_LEASE_TTL_SECONDS)


def _unregister_active(job_id: str | None) -> None:
    if job_id:
        with _ACTIVE_LOCK:
            _ACTIVE_JOBS.pop(job_id, None)


def is_job_locally_active(job_id: str) -> bool:
    with _ACTIVE_LOCK:
        return job_id in _ACTIVE_JOBS


def clear_active_job_registry() -> None:
    """仅用于测试与进程重启恢复：清空当前进程的活跃任务登记。"""
    with _ACTIVE_LOCK:
        _ACTIVE_JOBS.clear()


def mark_running(session: Session, job: Job, message: str = "正在执行") -> None:
    job.status = "running"
    job.progress = max(job.progress, 5)
    job.stage_message = message
    job.attempts += 1
    job.started_at = job.started_at or _now()
    _register_active(job)
    session.add(job)
    session.commit()


def heartbeat_job(
    session: Session,
    job: Job,
    *,
    progress: int | None = None,
    message: str | None = None,
) -> None:
    """执行中的任务续租心跳，供卡死监测识别真实活跃任务。"""
    if job.status != "running":
        return
    _register_active(job)
    if progress is not None:
        job.progress = max(0, min(100, int(progress)))
    if message is not None:
        job.stage_message = message
    session.add(job)
    session.commit()


def mark_progress(session: Session, job: Job, progress: int, message: str) -> None:
    job.progress = progress
    job.stage_message = message
    if job.status == "running":
        _register_active(job)
    session.add(job)
    session.commit()


def mark_succeeded(
    session: Session,
    job: Job,
    result: dict[str, Any],
    message: str = "执行完成",
) -> None:
    _unregister_active(job.id)
    job.status = "succeeded"
    job.progress = 100
    job.stage_message = message
    job.result_json = json.dumps(result, ensure_ascii=False, default=str)
    job.checkpoint_json = "{}"
    job.finished_at = _now()
    job.error_code = None
    job.error_message = None
    job.lease_owner = None
    job.lease_until = None
    session.add(job)
    session.commit()


def mark_failed(session: Session, job: Job, error: Exception | str, code: str = "JOB_FAILED") -> None:
    _unregister_active(job.id)
    message = str(error)
    job.status = "failed"
    job.progress = 100
    job.stage_message = "执行失败"
    job.error_code = code
    job.error_message = message[:4000]
    job.finished_at = _now()
    job.lease_owner = None
    job.lease_until = None
    session.add(job)
    session.commit()


def reset_for_retry(session: Session, job: Job) -> Job:
    if job.status != "failed":
        raise ValueError("只有失败任务可以重试")
    _unregister_active(job.id)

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
    _unregister_active(job.id)

    job.status = "cancelled"
    job.progress = 100
    job.stage_message = message
    job.finished_at = _now()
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
    clear_active_job_registry()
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


def reap_stale_jobs(
    session: Session,
    *,
    now: datetime | None = None,
    lease_ttl_seconds: int = JOB_LEASE_TTL_SECONDS,
    queued_timeout_seconds: int = JOB_STALE_QUEUED_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """任务兜底回收：回收租约过期/无人认领的 running 与超时 queued 任务。

    只做进程内状态机与数据库恢复，不做任何外部进程注入或强制杀线程。
    仍由当前进程登记为活跃的任务会被自动续租，避免长模型调用被误杀。
    """
    current = _ensure_utc(now) or _now()
    ttl = timedelta(seconds=max(5, int(lease_ttl_seconds)))
    queued_timeout = timedelta(seconds=max(5, int(queued_timeout_seconds)))
    statement = select(Job).where(Job.status.in_(["queued", "running"]))
    jobs = list(session.exec(statement).all())
    reaped: list[dict[str, Any]] = []

    for job in jobs:
        if job.status == "running":
            if is_job_locally_active(job.id):
                # 当前进程仍在执行：续租而不回收；模型调用可能持续数分钟。
                job.lease_owner = _lease_owner()
                job.lease_until = current + ttl
                session.add(job)
                session.commit()
                continue
            lease_until = _ensure_utc(job.lease_until)
            started_at = _ensure_utc(job.started_at)
            stale_before_lease = lease_until is None and (
                started_at is None or current - started_at >= ttl
            )
            lease_expired = lease_until is not None and lease_until <= current
            if not stale_before_lease and not lease_expired:
                continue
            code = "JOB_HEARTBEAT_TIMEOUT"
            reason = "任务执行租约已过期且当前进程无活跃执行器，已回收为失败"
            stage = "任务心跳超时，已回收"
        else:
            created_at = _ensure_utc(job.created_at)
            if created_at is not None and current - created_at < queued_timeout:
                continue
            code = "JOB_QUEUE_TIMEOUT"
            reason = "任务排队超过等待上限仍未开始执行，已回收为失败"
            stage = "任务排队超时，已回收"

        chapter_state_restored = _restore_interrupted_blueprint_chapter(session, job)
        old_lease_owner = job.lease_owner
        job.status = "failed"
        job.progress = 100
        job.stage_message = stage
        job.error_code = code
        job.error_message = reason
        job.finished_at = current
        job.lease_owner = None
        job.lease_until = None
        session.add(job)
        append_event(
            session,
            job,
            "error",
            {
                "code": code,
                "message": reason,
                "job_type": job.job_type,
                "stale_reason": "lease_expired" if code == "JOB_HEARTBEAT_TIMEOUT" else "queue_timeout",
                "old_lease_owner": old_lease_owner,
                "chapter_state_restored": chapter_state_restored,
                "recovery_hint": "可重试失败任务；若保留检查点，可从检查点继续生成。",
                "reaped_at": current.isoformat(),
            },
        )
        reaped.append(
            {
                "id": job.id,
                "job_type": job.job_type,
                "chapter_id": job.chapter_id,
                "code": code,
                "chapter_state_restored": chapter_state_restored,
            }
        )
    if reaped:
        session.commit()
    return {"reaped": len(reaped), "jobs": reaped, "checked_at": current.isoformat()}
