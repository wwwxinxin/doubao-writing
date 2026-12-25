from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import datetime, timezone

import time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, desc, func, select

from app.agents.draft_agent import DraftAgent
from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.agents.review_agent import FIX_PROMPT_VERSION, ReviewAgent
from app.database import engine, get_session
from app.llm.gateway import llm_gateway
from app.models import (
    Chapter,
    ChapterReview,
    ChapterVersion,
    FactEvent,
    Job,
    ModelTrace,
    Project,
)
from app.schemas import (
    BlueprintRead,
    BlueprintSaveRequest,
    ChapterContentRead,
    ChapterCreate,
    ChapterRead,
    ChapterRecapGenerateResponse,
    ChapterUpdate,
    ChapterVersionRead,
    ContentSave,
    JobRead,
    ReviewRead,
)
from app.services import (
    auto_fix_service,
    blueprint_service,
    chapter_merge_service,
    draft_service,
    fact_service,
    generation_control,
    job_service,
    recap_service,
    review_config_service,
    review_service,
)
from app.services.trace_service import record_model_trace

router = APIRouter()


def count_words(text: str) -> int:
    """中文按非空白字符计数，英文单词也能得到近似结果。"""
    if not text:
        return 0
    return len(re.sub(r"\s+", "", text))


def _start_generation_job(
    session: Session,
    *,
    project_id: str,
    chapter_id: str,
    job_type: str,
    message: str,
    input_data: dict | None = None,
) -> Job:
    job = job_service.create_job(
        session,
        project_id=project_id,
        chapter_id=chapter_id,
        job_type=job_type,
        input_data=input_data,
        max_attempts=1,
    )
    job_service.mark_running(session, job, message)
    return job


def _finish_generation_job(
    job_id: str | None,
    status: str,
    *,
    result: dict | None = None,
    message: str | None = None,
    error: str | None = None,
) -> None:
    if not job_id:
        return
    with Session(engine) as session:
        job = session.get(Job, job_id)
        if job is None or job.status in {"succeeded", "cancelled", "failed"}:
            return

        if status == "succeeded":
            job_service.mark_succeeded(
                session, job, result or {}, message or "生成完成"
            )
        elif status == "cancelled":
            job_service.mark_cancelled(session, job, message or "生成已取消")
        else:
            job_service.mark_failed(
                session, job, error or message or "生成失败", code="GENERATION_FAILED"
            )


def _ensure_chapter_not_running(session: Session, chapter_id: str) -> None:
    if generation_control.get_active(chapter_id) is not None:
        raise HTTPException(status_code=409, detail="该章节正在生成，请先停止任务后再操作")

    active_job = session.exec(
        select(Job).where(
            Job.chapter_id == chapter_id,
            Job.status.in_(["queued", "running"]),
        )
    ).first()
    if active_job is not None:
        raise HTTPException(status_code=409, detail="该章节存在排队中或运行中的任务，请先取消或等待结束")


@router.get("/project/{project_id}", response_model=list[ChapterRead])
def list_chapters(project_id: str, session: Session = Depends(get_session)):
    statement = (
        select(Chapter)
        .where(Chapter.project_id == project_id)
        .order_by(Chapter.chapter_no.asc())
    )
    return session.exec(statement).all()


@router.post("/project/{project_id}", response_model=ChapterRead, status_code=201)
def create_chapter(
    project_id: str,
    payload: ChapterCreate,
    session: Session = Depends(get_session),
):
    chapter_no = payload.chapter_no
    if chapter_no is None:
        max_no = session.exec(
            select(func.max(Chapter.chapter_no)).where(
                Chapter.project_id == project_id
            )
        ).first()
        chapter_no = (max_no or 0) + 1

    chapter = Chapter(
        project_id=project_id,
        chapter_no=chapter_no,
        title=payload.title or f"第 {chapter_no} 章",
    )
    session.add(chapter)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="章节号已存在")
    session.refresh(chapter)
    return chapter


@router.post("/project/{project_id}/recaps/generate/stream")
async def batch_generate_chapter_recaps(
    project_id: str,
    overwrite: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project_id)
        .order_by(Chapter.chapter_no.asc())
    ).all()

    candidates: list[dict[str, object]] = []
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

    async def event_generator():
        total = len(candidates)
        yield _sse(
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

        for index, item in enumerate(candidates, start=1):
            chapter_id = str(item["id"])
            yield _sse(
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

                    result = await recap_service.generate_recap_draft(chapter, content)
                    chapter.recap = result.recap
                    chapter.updated_at = datetime.now(timezone.utc)
                    write_session.add(chapter)
                    write_session.commit()

                generated += 1
                yield _sse(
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
                yield _sse(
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

        yield _sse(
            "done",
            {
                "total": total,
                "generated": generated,
                "failed": failed,
                "skipped_existing": skipped_existing,
                "skipped_empty": skipped_empty,
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.delete("/{chapter_id}")
def delete_chapter(chapter_id: str, session: Session = Depends(get_session)):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    _ensure_chapter_not_running(session, chapter_id)

    versions = session.exec(
        select(ChapterVersion).where(ChapterVersion.chapter_id == chapter_id)
    ).all()
    for version in versions:
        session.delete(version)

    reviews = session.exec(
        select(ChapterReview).where(ChapterReview.chapter_id == chapter_id)
    ).all()
    for review in reviews:
        session.delete(review)

    facts = session.exec(
        select(FactEvent).where(FactEvent.chapter_id == chapter_id)
    ).all()
    for fact in facts:
        session.delete(fact)

    # 任务和模型调用记录属于执行审计数据，保留在项目历史中，仅解除章节关联。
    jobs = session.exec(select(Job).where(Job.chapter_id == chapter_id)).all()
    for job in jobs:
        job.chapter_id = None
        session.add(job)

    traces = session.exec(
        select(ModelTrace).where(ModelTrace.chapter_id == chapter_id)
    ).all()
    for trace in traces:
        trace.chapter_id = None
        session.add(trace)

    session.delete(chapter)
    session.commit()
    return {"deleted": True, "chapter_id": chapter_id}


@router.post("/{source_id}/merge-into/{target_id}")
def merge_chapters(
    source_id: str,
    target_id: str,
    session: Session = Depends(get_session),
):
    source = session.get(Chapter, source_id)
    target = session.get(Chapter, target_id)
    if source is None or target is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    _ensure_chapter_not_running(session, source_id)
    _ensure_chapter_not_running(session, target_id)

    try:
        result = chapter_merge_service.merge_adjacent_chapters(
            session,
            source_id=source_id,
            target_id=target_id,
        )
    except chapter_merge_service.ChapterMergeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return result


@router.patch("/{chapter_id}", response_model=ChapterRead)
def update_chapter(
    chapter_id: str,
    payload: ChapterUpdate,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    provided_fields = payload.model_fields_set
    if "title" not in provided_fields and "recap" not in provided_fields:
        raise HTTPException(status_code=400, detail="没有需要更新的章节字段")

    changed = False
    if "title" in provided_fields:
        title = (payload.title or "").strip()
        if not title:
            raise HTTPException(status_code=400, detail="章节标题不能为空")
        chapter.title = title
        changed = True

    if "recap" in provided_fields:
        recap = (payload.recap or "").strip()
        chapter.recap = recap or None
        changed = True

    if changed:
        chapter.updated_at = datetime.now(timezone.utc)
    session.add(chapter)
    session.commit()
    session.refresh(chapter)
    return chapter


@router.post(
    "/{chapter_id}/recap/generate",
    response_model=ChapterRecapGenerateResponse,
)
async def generate_chapter_recap(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    version = review_service.get_latest_content_version(session, chapter_id)
    content = (version.content_md or "").strip() if version else ""
    if not content:
        raise HTTPException(status_code=400, detail="当前章节没有可生成回顾的正文")

    try:
        generated = await recap_service.generate_recap_draft(chapter, content)
    except recap_service.RecapGenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return ChapterRecapGenerateResponse(
        chapter_id=chapter.id,
        recap=generated.recap,
        version_id=version.id if version else None,
        prompt_version=generated.prompt_version,
        model_name=generated.model_name,
    )


@router.get("/{chapter_id}", response_model=ChapterRead)
def get_chapter(chapter_id: str, session: Session = Depends(get_session)):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    return chapter


@router.get("/{chapter_id}/content", response_model=ChapterContentRead)
def get_chapter_content(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    version = None
    if chapter.current_version_id:
        version = session.get(ChapterVersion, chapter.current_version_id)

    if version is None:
        version = session.exec(
            select(ChapterVersion)
            .where(ChapterVersion.chapter_id == chapter_id)
            .order_by(desc(ChapterVersion.version_no))
        ).first()

    return ChapterContentRead(
        chapter_id=chapter.id,
        content_md=version.content_md if version else "",
        version_id=version.id if version else None,
        version_no=version.version_no if version else None,
        word_count=chapter.word_count,
    )


@router.put("/{chapter_id}/content", response_model=ChapterVersionRead)
def save_chapter_content(
    chapter_id: str,
    payload: ContentSave,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    if chapter.locked:
        raise HTTPException(status_code=409, detail="章节已锁定，不能直接覆盖")

    latest = session.exec(
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id == chapter_id)
        .order_by(desc(ChapterVersion.version_no))
    ).first()
    version_no = (latest.version_no + 1) if latest else 1

    content_hash = hashlib.sha256(payload.content_md.encode("utf-8")).hexdigest()
    version = ChapterVersion(
        chapter_id=chapter_id,
        version_no=version_no,
        parent_version_id=latest.id if latest else None,
        kind="manual_save",
        label=payload.label or f"手动保存 v{version_no}",
        content_md=payload.content_md,
        content_hash=content_hash,
        source="manual",
        created_by="local",
    )

    chapter.word_count = count_words(payload.content_md)
    chapter.current_version_id = version.id
    chapter.updated_at = datetime.now(timezone.utc)
    if chapter.status in {
        "planned",
        "blueprint_generating",
        "blueprint_waiting_user",
        "ready_for_draft",
    }:
        chapter.status = "draft_ready"

    session.add(version)
    session.add(chapter)
    session.commit()
    session.refresh(version)
    return version


def _latest_blueprint_version(session: Session, chapter_id: str) -> ChapterVersion | None:
    return session.exec(
        select(ChapterVersion)
        .where(
            ChapterVersion.chapter_id == chapter_id,
            ChapterVersion.kind == "blueprint",
        )
        .order_by(desc(ChapterVersion.version_no))
    ).first()


def _blueprint_read(chapter: Chapter, version: ChapterVersion | None) -> BlueprintRead:
    try:
        blueprint = json.loads(chapter.blueprint_json or "{}")
    except json.JSONDecodeError:
        blueprint = {}

    if not blueprint and version is not None:
        try:
            blueprint = json.loads(version.structured_json or "{}")
        except json.JSONDecodeError:
            blueprint = {}

    return BlueprintRead(
        chapter_id=chapter.id,
        blueprint=blueprint if isinstance(blueprint, dict) else {},
        blueprint_status=chapter.blueprint_status,
        version_id=version.id if version else None,
        version_no=version.version_no if version else None,
    )


@router.get("/{chapter_id}/blueprint", response_model=BlueprintRead)
def get_chapter_blueprint(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    return _blueprint_read(chapter, _latest_blueprint_version(session, chapter_id))


@router.post(
    "/{chapter_id}/blueprint/generate",
    response_model=JobRead,
    status_code=202,
)
def generate_chapter_blueprint(
    chapter_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    active_job = job_service.get_active_chapter_job(session, chapter_id, "blueprint_generate")
    if active_job is not None:
        return active_job

    l1 = blueprint_service.get_approved_outline(session, chapter.project_id, "L1")
    l2 = blueprint_service.get_approved_outline(session, chapter.project_id, "L2")
    if l1 is None or l2 is None:
        raise HTTPException(status_code=409, detail="请先批准 L1 总纲和 L2 卷纲")

    job = job_service.create_job(
        session,
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        job_type="blueprint_generate",
        input_data={
            "chapter_no": chapter.chapter_no,
            "previous_blueprint_status": chapter.blueprint_status,
            "previous_chapter_status": chapter.status,
        },
    )

    chapter.blueprint_status = "generating"
    if not chapter.current_version_id and chapter.status in {
        "planned",
        "blueprint_waiting_user",
        "ready_for_draft",
    }:
        chapter.status = "blueprint_generating"
    chapter.updated_at = datetime.now(timezone.utc)
    session.add(chapter)
    session.commit()

    background_tasks.add_task(blueprint_service.run_blueprint_job, job.id)
    return job


@router.put("/{chapter_id}/blueprint", response_model=BlueprintRead)
def save_chapter_blueprint(
    chapter_id: str,
    payload: BlueprintSaveRequest,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    if chapter.blueprint_status == "approved":
        raise HTTPException(status_code=409, detail="蓝图已批准锁定；如需修改请重新生成")

    try:
        version = blueprint_service.save_blueprint_version(
            session,
            chapter,
            payload.blueprint,
            source="manual",
        )
    except blueprint_service.BlueprintValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _blueprint_read(chapter, version)


@router.post("/{chapter_id}/blueprint/approve", response_model=BlueprintRead)
def approve_chapter_blueprint(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    version = _latest_blueprint_version(session, chapter_id)
    blueprint = _blueprint_read(chapter, version).blueprint
    if not blueprint:
        raise HTTPException(status_code=400, detail="蓝图内容为空，不能批准")

    chapter.blueprint_status = "approved"
    if not chapter.current_version_id and chapter.status in {
        "planned",
        "blueprint_generating",
        "blueprint_waiting_user",
    }:
        chapter.status = "ready_for_draft"
    chapter.updated_at = datetime.now(timezone.utc)
    session.add(chapter)
    session.commit()
    session.refresh(chapter)

    return _blueprint_read(chapter, version)


def _sse(event: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


@router.get("/{chapter_id}/context")
def get_chapter_context(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    bundle = fact_service.build_continuity_bundle(
        session, chapter.project_id, chapter
    )
    return {
        "chapter_id": chapter_id,
        "continuity_context": bundle["context"],
        "context_stats": bundle["stats"],
    }


@router.post("/{chapter_id}/draft/stream")
async def stream_ai_draft(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    blueprint_version = _latest_blueprint_version(session, chapter_id)
    blueprint_data = _blueprint_read(chapter, blueprint_version).blueprint
    if chapter.blueprint_status != "approved" or not blueprint_data:
        raise HTTPException(status_code=409, detail="请先生成并批准章节蓝图，再生成正文")

    l1 = blueprint_service.get_approved_outline(session, chapter.project_id, "L1")
    l2 = blueprint_service.get_approved_outline(session, chapter.project_id, "L2")
    if l1 is None or l2 is None:
        raise HTTPException(status_code=409, detail="请先批准 L1 总纲和 L2 卷纲")

    project = session.get(Project, chapter.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    continuity_context = fact_service.build_continuity_context(
        session, chapter.project_id, chapter
    )
    messages = DraftAgent.build_messages(
        project=project,
        chapter=chapter,
        blueprint=blueprint_data,
        l1_markdown=l1.content_md or "",
        l2_markdown=l2.content_md or "",
        continuity_context=continuity_context,
    )
    blueprint_version_id = blueprint_version.id if blueprint_version else None
    cancel_token = generation_control.register(chapter_id, "draft")
    if cancel_token is None:
        raise HTTPException(status_code=409, detail="该章节已有正在进行的生成任务")

    try:
        generation_job = _start_generation_job(
            session,
            project_id=chapter.project_id,
            chapter_id=chapter_id,
            job_type="draft_generate",
            message="正在流式生成正文",
            input_data={"blueprint_version_id": blueprint_version_id},
        )
        cancel_token.job_id = generation_job.id
    except Exception:
        generation_control.unregister(chapter_id, cancel_token)
        raise

    async def event_generator():
        started = time.perf_counter()
        chunks: list[str] = []

        yield _sse(
            "start",
            {"chapter_id": chapter_id, "job_id": generation_job.id},
        )

        try:
            async for delta in llm_gateway.chat_stream(messages, temperature=0.85):
                cancel_token.raise_if_cancelled()
                chunks.append(delta)
                yield _sse("delta", {"text": delta})

            cancel_token.raise_if_cancelled()
            content = "".join(chunks).strip()
            if not content:
                raise RuntimeError("模型未返回有效正文")

            with Session(engine) as save_session:
                db_chapter = save_session.get(Chapter, chapter_id)
                if db_chapter is None:
                    raise RuntimeError("章节不存在")
                version = draft_service.save_ai_draft(
                    save_session,
                    db_chapter,
                    content,
                    model_name=llm_gateway.model,
                    blueprint_version_id=blueprint_version_id,
                )
                version_id = version.id
                version_no = version.version_no
                word_count = db_chapter.word_count

            latency_ms = int((time.perf_counter() - started) * 1000)
            record_model_trace(
                project_id=chapter.project_id,
                chapter_id=chapter_id,
                agent_name=DraftAgent.name,
                prompt_version=DraftAgent.prompt_version,
                messages=messages,
                response_content=content,
                latency_ms=latency_ms,
                status="success",
            )

            _finish_generation_job(
                generation_job.id,
                "succeeded",
                result={
                    "version_id": version_id,
                    "version_no": version_no,
                    "word_count": word_count,
                },
                message=f"正文已生成并保存为 v{version_no}",
            )
            yield _sse(
                "done",
                {
                    "version_id": version_id,
                    "version_no": version_no,
                    "word_count": word_count,
                    "job_id": generation_job.id,
                },
            )
        except generation_control.GenerationCancelled:
            _finish_generation_job(
                generation_job.id,
                "cancelled",
                message="正文生成已取消，未保存完整版本",
            )
            yield _sse("cancelled", {"message": "正文生成已取消，未保存完整版本。"})
        except asyncio.CancelledError:
            _finish_generation_job(
                generation_job.id,
                "cancelled",
                message="客户端连接中断，正文生成停止",
            )
            raise
        except Exception as exc:  # noqa: BLE001 - SSE 需要把错误发送给前端
            _finish_generation_job(generation_job.id, "failed", error=str(exc))
            latency_ms = int((time.perf_counter() - started) * 1000)
            record_model_trace(
                project_id=chapter.project_id,
                chapter_id=chapter_id,
                agent_name=DraftAgent.name,
                prompt_version=DraftAgent.prompt_version,
                messages=messages,
                latency_ms=latency_ms,
                status="failed",
                error_message=str(exc),
            )
            yield _sse("error", {"message": str(exc)})
        finally:
            generation_control.unregister(chapter_id, cancel_token)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{chapter_id}/reviews", response_model=list[ReviewRead])
def list_chapter_reviews(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    reviews = session.exec(
        select(ChapterReview)
        .where(ChapterReview.chapter_id == chapter_id)
        .order_by(desc(ChapterReview.round_no))
    ).all()
    return [review_service.review_to_dict(review) for review in reviews]


@router.post("/{chapter_id}/review", response_model=ReviewRead)
async def review_chapter(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    draft_version = review_service.get_latest_content_version(session, chapter_id)
    draft_text = (draft_version.content_md or "").strip() if draft_version else ""
    if not draft_text:
        raise HTTPException(status_code=400, detail="当前章节没有可审阅的正文")

    blueprint_version = _latest_blueprint_version(session, chapter_id)
    blueprint_data = _blueprint_read(chapter, blueprint_version).blueprint
    if chapter.blueprint_status != "approved" or not blueprint_data:
        raise HTTPException(status_code=409, detail="请先批准章节蓝图，再审稿")

    l1 = blueprint_service.get_approved_outline(session, chapter.project_id, "L1")
    l2 = blueprint_service.get_approved_outline(session, chapter.project_id, "L2")
    if l1 is None or l2 is None:
        raise HTTPException(status_code=409, detail="请先批准 L1 总纲和 L2 卷纲")

    project = session.get(Project, chapter.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    continuity_context = fact_service.build_continuity_context(
        session, chapter.project_id, chapter
    )
    messages = ReviewAgent.build_review_messages(
        project=project,
        chapter=chapter,
        draft=draft_text,
        blueprint=blueprint_data,
        l1_markdown=l1.content_md or "",
        l2_markdown=l2.content_md or "",
        continuity_context=continuity_context,
    )

    started = time.perf_counter()
    try:
        response_content, usage = await llm_gateway.chat(
            messages,
            temperature=0.25,
            max_tokens=4000,
            json_mode=True,
        )
    except Exception as exc:
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter.id,
            agent_name=ReviewAgent.name,
            prompt_version=ReviewAgent.prompt_version,
            messages=messages,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="failed",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=f"审稿模型调用失败：{exc}") from exc

    review_config = review_config_service.get_review_config(project)
    try:
        parsed = OutlineAgent.parse_json(response_content)
        normalized = review_service.normalize_review(
            parsed,
            ignored_categories=review_config["ignored_categories"],
            severity_overrides=review_config["severity_overrides"],
        )
    except (OutlineParseError, ValueError) as exc:
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter.id,
            agent_name=ReviewAgent.name,
            prompt_version=ReviewAgent.prompt_version,
            messages=messages,
            response_content=response_content,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="parse_error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=f"审稿结果解析失败：{exc}") from exc

    review = review_service.create_review(
        session,
        chapter=chapter,
        draft_version=draft_version,
        normalized=normalized,
        model_name=llm_gateway.model,
    )

    record_model_trace(
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        agent_name=ReviewAgent.name,
        prompt_version=ReviewAgent.prompt_version,
        messages=messages,
        response_content=response_content,
        usage=usage,
        latency_ms=int((time.perf_counter() - started) * 1000),
        status="success",
    )

    return review_service.review_to_dict(review)


@router.post("/{chapter_id}/fix/stream")
async def fix_chapter_stream(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    draft_version = review_service.get_latest_content_version(session, chapter_id)
    draft_text = (draft_version.content_md or "").strip() if draft_version else ""
    if not draft_text:
        raise HTTPException(status_code=400, detail="当前章节没有可修复的正文")

    blueprint_version = _latest_blueprint_version(session, chapter_id)
    blueprint_data = _blueprint_read(chapter, blueprint_version).blueprint
    if chapter.blueprint_status != "approved" or not blueprint_data:
        raise HTTPException(status_code=409, detail="请先批准章节蓝图，再进行修复")

    review = review_service.get_latest_review(session, chapter_id)
    if review is None:
        raise HTTPException(status_code=409, detail="请先执行 AI 审稿")

    review_data = review_service.review_to_dict(review)
    if review.passed or not review_data["issues"]:
        raise HTTPException(status_code=409, detail="最新审稿未发现需要修复的问题")

    project = session.get(Project, chapter.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    continuity_context = fact_service.build_continuity_context(
        session, chapter.project_id, chapter
    )
    messages = ReviewAgent.build_fix_messages(
        project=project,
        chapter=chapter,
        draft=draft_text,
        blueprint=blueprint_data,
        review=review_data,
        continuity_context=continuity_context,
    )
    blueprint_version_id = blueprint_version.id if blueprint_version else None
    review_id = review.id
    cancel_token = generation_control.register(chapter_id, "fix")
    if cancel_token is None:
        raise HTTPException(status_code=409, detail="该章节已有正在进行的生成任务")

    try:
        generation_job = _start_generation_job(
            session,
            project_id=chapter.project_id,
            chapter_id=chapter_id,
            job_type="fix_generate",
            message="正在根据审稿意见流式修复",
            input_data={
                "review_id": review_id,
                "blueprint_version_id": blueprint_version_id,
            },
        )
        cancel_token.job_id = generation_job.id
    except Exception:
        generation_control.unregister(chapter_id, cancel_token)
        raise

    async def event_generator():
        started = time.perf_counter()
        chunks: list[str] = []
        yield _sse(
            "start",
            {
                "chapter_id": chapter_id,
                "review_id": review_id,
                "job_id": generation_job.id,
            },
        )

        try:
            async for delta in llm_gateway.chat_stream(messages, temperature=0.7):
                cancel_token.raise_if_cancelled()
                chunks.append(delta)
                yield _sse("delta", {"text": delta})

            cancel_token.raise_if_cancelled()
            content = "".join(chunks).strip()
            if not content:
                raise RuntimeError("模型未返回有效修复稿")

            with Session(engine) as save_session:
                db_chapter = save_session.get(Chapter, chapter_id)
                if db_chapter is None:
                    raise RuntimeError("章节不存在")

                version = draft_service.save_ai_fix(
                    save_session,
                    db_chapter,
                    content,
                    model_name=llm_gateway.model,
                    review_id=review_id,
                    blueprint_version_id=blueprint_version_id,
                )

                db_review = save_session.get(ChapterReview, review_id)
                if db_review is not None:
                    db_review.fix_version_id = version.id
                    save_session.add(db_review)
                    save_session.commit()

                version_id = version.id
                version_no = version.version_no
                word_count = db_chapter.word_count

            record_model_trace(
                project_id=chapter.project_id,
                chapter_id=chapter_id,
                agent_name="fix_agent",
                prompt_version=FIX_PROMPT_VERSION,
                messages=messages,
                response_content=content,
                latency_ms=int((time.perf_counter() - started) * 1000),
                status="success",
            )

            _finish_generation_job(
                generation_job.id,
                "succeeded",
                result={
                    "version_id": version_id,
                    "version_no": version_no,
                    "word_count": word_count,
                    "review_id": review_id,
                },
                message=f"修复稿已保存为 v{version_no}",
            )
            yield _sse(
                "done",
                {
                    "version_id": version_id,
                    "version_no": version_no,
                    "word_count": word_count,
                    "review_id": review_id,
                    "job_id": generation_job.id,
                },
            )
        except generation_control.GenerationCancelled:
            _finish_generation_job(
                generation_job.id,
                "cancelled",
                message="修复生成已取消，未保存新的修复版本",
            )
            yield _sse("cancelled", {"message": "修复生成已取消，未保存新的修复版本。"})
        except asyncio.CancelledError:
            _finish_generation_job(
                generation_job.id,
                "cancelled",
                message="客户端连接中断，修复生成停止",
            )
            raise
        except Exception as exc:  # noqa: BLE001 - SSE 错误需要发送到前端
            _finish_generation_job(generation_job.id, "failed", error=str(exc))
            record_model_trace(
                project_id=chapter.project_id,
                chapter_id=chapter_id,
                agent_name="fix_agent",
                prompt_version=FIX_PROMPT_VERSION,
                messages=messages,
                latency_ms=int((time.perf_counter() - started) * 1000),
                status="failed",
                error_message=str(exc),
            )
            yield _sse("error", {"message": str(exc)})
        finally:
            generation_control.unregister(chapter_id, cancel_token)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{chapter_id}/auto-fix/stream")
async def auto_fix_stream(
    chapter_id: str,
    max_fix_rounds: int = Query(2, ge=1, le=5),
    fix_scope: str = Query(
        "blocker_major",
        pattern="^(blocker_only|blocker_major|all)$",
    ),
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    draft_version = review_service.get_latest_content_version(session, chapter_id)
    draft_text = (draft_version.content_md or "").strip() if draft_version else ""
    if not draft_text:
        raise HTTPException(status_code=400, detail="当前章节没有可审阅和修复的正文")

    blueprint_version = _latest_blueprint_version(session, chapter_id)
    blueprint_data = _blueprint_read(chapter, blueprint_version).blueprint
    if chapter.blueprint_status != "approved" or not blueprint_data:
        raise HTTPException(status_code=409, detail="请先批准章节蓝图，再执行自动审稿修复")

    l1 = blueprint_service.get_approved_outline(session, chapter.project_id, "L1")
    l2 = blueprint_service.get_approved_outline(session, chapter.project_id, "L2")
    if l1 is None or l2 is None:
        raise HTTPException(status_code=409, detail="请先批准 L1 总纲和 L2 卷纲")

    project = session.get(Project, chapter.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    blueprint_version_id = blueprint_version.id if blueprint_version else None
    cancel_token = generation_control.register(chapter_id, "auto_fix")
    if cancel_token is None:
        raise HTTPException(status_code=409, detail="该章节已有正在进行的生成任务")

    try:
        generation_job = _start_generation_job(
            session,
            project_id=chapter.project_id,
            chapter_id=chapter_id,
            job_type="auto_fix_generate",
            message="正在执行自动审稿修复循环",
            input_data={
                "max_fix_rounds": max_fix_rounds,
                "fix_scope": fix_scope,
                "blueprint_version_id": blueprint_version_id,
            },
        )
        cancel_token.job_id = generation_job.id
    except Exception:
        generation_control.unregister(chapter_id, cancel_token)
        raise

    async def event_generator():
        terminal_error: str | None = None
        done_data: dict | None = None
        try:
            async for event, data in auto_fix_service.run_auto_fix_loop(
                chapter_id=chapter_id,
                project_id=chapter.project_id,
                blueprint=blueprint_data,
                blueprint_version_id=blueprint_version_id,
                l1_markdown=l1.content_md or "",
                l2_markdown=l2.content_md or "",
                max_fix_rounds=max_fix_rounds,
                fix_scope=fix_scope,
                cancel_token=cancel_token,
            ):
                if event == "error":
                    terminal_error = data.get("message") if isinstance(data, dict) else str(data)
                if event == "done" and isinstance(data, dict):
                    done_data = data
                yield _sse(event, data)

            if terminal_error:
                _finish_generation_job(
                    generation_job.id,
                    "failed",
                    error=terminal_error,
                )
            else:
                _finish_generation_job(
                    generation_job.id,
                    "succeeded",
                    result=done_data or {},
                    message="自动审稿修复循环结束",
                )
        except generation_control.GenerationCancelled:
            _finish_generation_job(
                generation_job.id,
                "cancelled",
                message="自动审稿修复已取消；已完成的修复版本会保留",
            )
            yield _sse(
                "cancelled",
                {"message": "自动审稿修复已取消；已完成的修复版本会保留。"},
            )
        except asyncio.CancelledError:
            _finish_generation_job(
                generation_job.id,
                "cancelled",
                message="客户端连接中断，自动修复停止",
            )
            raise
        finally:
            generation_control.unregister(chapter_id, cancel_token)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{chapter_id}/generation/cancel")
async def cancel_generation(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    token = generation_control.request_cancel(chapter_id)
    if token is None:
        return {"cancelled": False, "message": "当前没有进行中的生成任务"}

    if token.job_id:
        with Session(engine) as job_session:
            generation_job = job_session.get(Job, token.job_id)
            if generation_job is not None and generation_job.status == "running":
                job_service.mark_progress(
                    job_session,
                    generation_job,
                    generation_job.progress,
                    "收到取消请求，等待当前生成阶段停止",
                )

    return {
        "cancelled": True,
        "operation": token.operation,
        "job_id": token.job_id,
    }


@router.get("/{chapter_id}/versions", response_model=list[ChapterVersionRead])
def list_versions(chapter_id: str, session: Session = Depends(get_session)):
    statement = (
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id == chapter_id)
        .order_by(desc(ChapterVersion.version_no))
    )
    return session.exec(statement).all()
