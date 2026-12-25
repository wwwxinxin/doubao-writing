from __future__ import annotations

import json
from typing import Any

from sqlmodel import Session, select

from app.database import engine
from app.models import Chapter, Job, utcnow
from app.services import (
    job_control,
    job_service,
    recap_service,
    review_service,
)

BATCH_RECAP_JOB_TYPE = "chapter_recap_batch"


def _scan_candidates(
    session: Session,
    project_id: str,
    overwrite: bool,
    limit: int,
) -> tuple[list[dict[str, Any]], int, int]:
    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project_id)
        .order_by(Chapter.chapter_no.asc())
    ).all()

    candidates: list[dict[str, Any]] = []
    skipped_existing = 0
    skipped_empty = 0

    for chapter in chapters:
        version = review_service.get_latest_content_version(session, chapter.id)
        content = (version.content_md or "").strip() if version else ""
        if not content:
            skipped_empty += 1
            continue
        if not overwrite and (chapter.recap or "").strip():
            skipped_existing += 1
            continue

        candidates.append(
            {
                "id": chapter.id,
                "chapter_no": chapter.chapter_no,
                "title": chapter.title,
            }
        )
        if len(candidates) >= limit:
            break

    return candidates, skipped_existing, skipped_empty


async def run_batch_recap_job(job_id: str) -> None:
    cancel_event = job_control.register(job_id)

    try:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None or job.status not in {"queued", "running"}:
                return

            params = json.loads(job.input_json or "{}")
            overwrite = bool(params.get("overwrite", False))
            limit = int(params.get("limit", 50))

            job_service.mark_running(session, job, "正在准备批量回顾")
            candidates, skipped_existing, skipped_empty = _scan_candidates(
                session, job.project_id, overwrite, limit
            )
            total = len(candidates)

            job_service.append_event(
                session,
                job,
                "start",
                {
                    "total": total,
                    "skipped_existing": skipped_existing,
                    "skipped_empty": skipped_empty,
                    "overwrite": overwrite,
                },
            )

            generated = 0
            failed = 0
            cancelled = False

            for index, item in enumerate(candidates, start=1):
                if cancel_event.is_set():
                    cancelled = True
                    break

                chapter_id = str(item["id"])
                label = f"第 {item['chapter_no']} 章《{item['title'] or '未命名'}》"

                job_service.mark_progress(
                    session,
                    job,
                    int((index - 1) / total * 100) if total else 100,
                    f"正在生成 {index}/{total}：{label}",
                )
                job_service.append_event(
                    session,
                    job,
                    "progress",
                    {
                        "index": index,
                        "total": total,
                        "chapter_id": chapter_id,
                        "chapter_no": item["chapter_no"],
                        "title": item["title"],
                        "status": "running",
                    },
                )

                try:
                    with Session(engine) as write_session:
                        chapter = write_session.get(Chapter, chapter_id)
                        if chapter is None:
                            raise RuntimeError("章节不存在")

                        version = review_service.get_latest_content_version(
                            write_session, chapter_id
                        )
                        content = (version.content_md or "").strip() if version else ""
                        if not content:
                            raise RuntimeError("章节正文为空")

                        result = await recap_service.generate_recap_draft(
                            chapter, content
                        )
                        chapter.recap = result.recap
                        chapter.updated_at = utcnow()
                        write_session.add(chapter)
                        write_session.commit()

                    generated += 1
                    job_service.append_event(
                        session,
                        job,
                        "progress",
                        {
                            "index": index,
                            "total": total,
                            "chapter_id": chapter_id,
                            "chapter_no": item["chapter_no"],
                            "title": item["title"],
                            "status": "succeeded",
                        },
                    )
                except Exception as exc:  # noqa: BLE001 - 单章失败不能中断整批
                    failed += 1
                    job_service.append_event(
                        session,
                        job,
                        "progress",
                        {
                            "index": index,
                            "total": total,
                            "chapter_id": chapter_id,
                            "chapter_no": item["chapter_no"],
                            "title": item["title"],
                            "status": "failed",
                            "error": str(exc),
                        },
                    )

            result_data = {
                "total": total,
                "generated": generated,
                "failed": failed,
                "skipped_existing": skipped_existing,
                "skipped_empty": skipped_empty,
                "cancelled": cancelled,
            }

            # 先落终态事件，再改 Job 状态，避免事件轮询提前退出时漏收 done。
            job_service.append_event(session, job, "done", result_data)
            if cancelled:
                job_service.mark_cancelled(session, job, "批量回顾已停止")
            else:
                job_service.mark_succeeded(
                    session,
                    job,
                    result_data,
                    f"批量回顾完成：成功 {generated} 章，失败 {failed} 章",
                )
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
                        "done",
                        {
                            "total": 0,
                            "generated": 0,
                            "failed": 1,
                            "fatal_error": str(exc),
                            "cancelled": False,
                        },
                    )
                finally:
                    job_service.mark_failed(error_session, failed_job, exc)
    finally:
        job_control.unregister(job_id)
