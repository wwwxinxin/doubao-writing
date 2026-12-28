from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, desc, func, select

from app.agents.base import resolve_word_bounds
from app.agents.draft_agent import DraftAgent
from app.agents.materials_agent import MaterialsAgent, POLISH_PROMPT_VERSION
from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.agents.review_agent import FIX_PROMPT_VERSION, ReviewAgent
from app.database import engine, get_session
from app.llm.gateway import ModelNotConfiguredError, llm_gateway
from app.models import (
    Chapter,
    ChapterReview,
    ChapterVersion,
    FactEvent,
    Job,
    ModelTrace,
    Project,
    Volume,
)
from app.schemas import (
    BlueprintRead,
    BlueprintSaveRequest,
    ChapterContentRead,
    ChapterCreate,
    ChapterLockUpdate,
    ChapterMoveRequest,
    ChapterPolishRequest,
    ChapterPolishResponse,
    ChapterRead,
    ChapterRecapGenerateResponse,
    ChapterUpdate,
    ChapterVersionRead,
    ContentSave,
    JobRead,
    ReviewRead,
    VersionCompareRead,
)
from app.services import (
    auto_fix_service,
    batch_recap_service,
    blueprint_service,
    budget_service,
    chapter_digest_service,
    chapter_merge_service,
    draft_service,
    export_service,
    fact_service,
    generation_control,
    generation_settings_service,
    job_service,
    materials_service,
    precheck_service,
    recap_service,
    review_config_service,
    review_consensus_service,
    review_service,
    version_diff_service,
)
from app.services.generation_hub import (
    TERMINAL_EVENTS,
    GenerationSession,
    generation_hub,
)
from app.services.trace_service import record_model_trace

router = APIRouter()
logger = logging.getLogger(__name__)

GENERATION_PERSISTED_SKIP_EVENTS = {"delta", "snapshot", "end"}


def count_words(text: str) -> int:
    """中文按非空白字符计数，英文单词也能得到近似结果。"""
    if not text:
        return 0
    return len(re.sub(r"\s+", "", text))


def _ensure_chapter_unlocked(chapter: Chapter, action: str) -> None:
    if chapter.locked:
        raise HTTPException(
            status_code=409,
            detail=f"章节已锁定，请先解锁后再{action}",
        )


def _ensure_chapter_writable(chapter: Chapter) -> None:
    _ensure_chapter_unlocked(chapter, "修改或重新生成正文")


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


def _persist_generation_checkpoint(
    job_id: str | None,
    content: str,
    phase: str = "streaming",
) -> None:
    if not job_id or not (content or "").strip():
        return

    try:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is not None and job.status == "running":
                job_service.save_generation_checkpoint(session, job, content, phase)
    except Exception:  # noqa: BLE001 - 检查点失败不能影响生成主流程
        logger.exception("写入生成片段检查点失败：job_id=%s", job_id)


def _get_checkpoint_continuation(
    session: Session,
    chapter: Chapter,
    checkpoint_job_id: str | None,
    allowed_job_types: set[str] | str,
) -> tuple[str, str | None, str | None]:
    if not checkpoint_job_id:
        return "", None, None

    if isinstance(allowed_job_types, str):
        allowed_job_types = {allowed_job_types}

    checkpoint_job = session.get(Job, checkpoint_job_id)
    if (
        checkpoint_job is None
        or checkpoint_job.chapter_id != chapter.id
        or checkpoint_job.project_id != chapter.project_id
        or checkpoint_job.job_type not in allowed_job_types
    ):
        raise HTTPException(status_code=404, detail="可续写的中断任务不存在")
    if checkpoint_job.status not in {"failed", "cancelled"}:
        raise HTTPException(
            status_code=409,
            detail="只能基于失败、取消或服务中断的任务片段续写",
        )
    checkpoint = job_service.get_generation_checkpoint(checkpoint_job)
    if not checkpoint:
        raise HTTPException(status_code=409, detail="该任务没有可续写的生成片段")
    return (
        str(checkpoint.get("content") or ""),
        checkpoint_job.id,
        checkpoint_job.job_type,
    )


def _finish_generation_job(
    job_id: str | None,
    status: str,
    *,
    result: dict | None = None,
    message: str | None = None,
    error: str | None = None,
    partial_content: str | None = None,
    checkpoint_phase: str = "interrupted",
) -> None:
    if not job_id:
        return
    with Session(engine) as session:
        job = session.get(Job, job_id)
        if job is None or job.status in {"succeeded", "cancelled", "failed"}:
            return

        if status in {"cancelled", "failed"} and partial_content is not None:
            job_service.set_generation_checkpoint(
                job, partial_content, checkpoint_phase
            )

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


def _record_generation_event(
    job_id: str,
    event_type: str,
    data: dict,
) -> None:
    """持久化低频生成阶段事件；逐字 delta 不入库，避免事件表快速膨胀。"""
    if not job_id or event_type in GENERATION_PERSISTED_SKIP_EVENTS:
        return

    try:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is not None:
                job_service.append_event(session, job, event_type, data)
    except Exception:  # noqa: BLE001 - 事件审计失败不应中断正文生成主流程
        logger.exception("写入生成任务事件失败：job_id=%s event=%s", job_id, event_type)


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


def _validate_volume_for_project(
    session: Session, project_id: str, volume_id: str | None
) -> str | None:
    if volume_id in (None, ""):
        return None
    volume = session.get(Volume, volume_id)
    if volume is None or volume.project_id != project_id:
        raise HTTPException(status_code=400, detail="分卷不存在或不属于当前项目")
    return volume_id


def _touch_project(session: Session, project_id: str) -> None:
    project = session.get(Project, project_id)
    if project is not None:
        project.updated_at = datetime.now(timezone.utc)
        session.add(project)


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

    volume_id = _validate_volume_for_project(session, project_id, payload.volume_id)
    chapter = Chapter(
        project_id=project_id,
        volume_id=volume_id,
        chapter_no=chapter_no,
        title=payload.title or f"第 {chapter_no} 章",
        target_words=payload.target_words,
    )
    session.add(chapter)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="章节号已存在")
    session.refresh(chapter)
    return chapter


@router.post(
    "/project/{project_id}/recaps/batch",
    response_model=JobRead,
    status_code=202,
)
def start_batch_generate_chapter_recaps(
    project_id: str,
    background_tasks: BackgroundTasks,
    overwrite: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    active_job = session.exec(
        select(Job)
        .where(
            Job.project_id == project_id,
            Job.job_type == batch_recap_service.BATCH_RECAP_JOB_TYPE,
            Job.status.in_(["queued", "running"]),
        )
        .order_by(desc(Job.created_at))
    ).first()
    if active_job is not None:
        raise HTTPException(status_code=409, detail="该项目已有正在执行的批量回顾任务")

    job = job_service.create_job(
        session,
        project_id=project_id,
        job_type=batch_recap_service.BATCH_RECAP_JOB_TYPE,
        input_data={"overwrite": overwrite, "limit": limit},
        max_attempts=1,
    )
    background_tasks.add_task(batch_recap_service.run_batch_recap_job, job.id)
    return job


@router.delete("/{chapter_id}")
def delete_chapter(chapter_id: str, session: Session = Depends(get_session)):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    _ensure_chapter_unlocked(chapter, "删除章节")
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

    _ensure_chapter_unlocked(source, "合并章节")
    _ensure_chapter_unlocked(target, "合并章节")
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
    if not provided_fields & {"title", "recap", "volume_id", "target_words"}:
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

    if "volume_id" in provided_fields:
        chapter.volume_id = _validate_volume_for_project(
            session, chapter.project_id, payload.volume_id
        )
        changed = True

    if "target_words" in provided_fields:
        chapter.target_words = payload.target_words
        changed = True

    if changed:
        chapter.updated_at = datetime.now(timezone.utc)
        _touch_project(session, chapter.project_id)
    session.add(chapter)
    session.commit()
    session.refresh(chapter)
    return chapter


@router.post("/{chapter_id}/move", response_model=list[ChapterRead])
def move_chapter(
    chapter_id: str,
    payload: ChapterMoveRequest,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    statement = select(Chapter).where(Chapter.project_id == chapter.project_id)
    if chapter.volume_id:
        statement = statement.where(Chapter.volume_id == chapter.volume_id)
    else:
        statement = statement.where(Chapter.volume_id.is_(None))
    siblings = list(session.exec(statement.order_by(Chapter.chapter_no.asc())).all())
    ids = [item.id for item in siblings]
    if chapter_id not in ids:
        raise HTTPException(status_code=400, detail="章节顺序异常，请刷新后重试")
    index = ids.index(chapter_id)
    target_index = index - 1 if payload.direction == "up" else index + 1
    if target_index < 0 or target_index >= len(siblings):
        raise HTTPException(status_code=400, detail="已经到达当前分组边界")

    other = siblings[target_index]
    max_no = session.exec(
        select(func.max(Chapter.chapter_no)).where(
            Chapter.project_id == chapter.project_id
        )
    ).first() or 0
    temp_no = int(max_no) + 1000
    chapter_no = chapter.chapter_no
    other_no = other.chapter_no
    connection = session.connection()
    connection.execute(
        text("UPDATE chapters SET chapter_no = :no WHERE id = :id"),
        {"no": temp_no, "id": chapter.id},
    )
    connection.execute(
        text("UPDATE chapters SET chapter_no = :no WHERE id = :id"),
        {"no": chapter_no, "id": other.id},
    )
    connection.execute(
        text("UPDATE chapters SET chapter_no = :no WHERE id = :id"),
        {"no": other_no, "id": chapter.id},
    )
    _touch_project(session, chapter.project_id)
    session.commit()
    session.expire_all()
    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == chapter.project_id)
        .order_by(Chapter.chapter_no.asc())
    ).all()
    return chapters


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
        current_version = session.get(ChapterVersion, chapter.current_version_id)
        if (
            current_version is not None
            and current_version.chapter_id == chapter_id
            and current_version.kind in review_service.CONTENT_VERSION_KINDS
            and (current_version.content_md or "").strip()
        ):
            version = current_version

    if version is None:
        version = review_service.get_latest_content_version(session, chapter_id)

    return ChapterContentRead(
        chapter_id=chapter.id,
        content_md=version.content_md if version else "",
        version_id=version.id if version else None,
        version_no=version.version_no if version else None,
        word_count=chapter.word_count,
    )


@router.get("/{chapter_id}/export")
def export_chapter_markdown(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    content = export_service.build_chapter_markdown(session, chapter)
    filename = export_service.safe_chapter_export_filename(chapter)
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": disposition},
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
    _ensure_chapter_writable(chapter)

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


@router.put("/{chapter_id}/lock", response_model=ChapterRead)
def set_chapter_locked(
    chapter_id: str,
    payload: ChapterLockUpdate,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    if payload.locked:
        _ensure_chapter_not_running(session, chapter_id)

    chapter.locked = payload.locked
    chapter.updated_at = datetime.now(timezone.utc)
    session.add(chapter)
    session.commit()
    session.refresh(chapter)
    return chapter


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


def _generation_stream_response(session: GenerationSession) -> StreamingResponse:
    async def event_generator():
        queue = session.subscribe()
        try:
            while True:
                event_name, data = await queue.get()
                yield _sse(event_name, data)
                if event_name in TERMINAL_EVENTS:
                    yield _sse("end", {"status": session.status})
                    break
        finally:
            session.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{chapter_id}/context")
async def get_chapter_context(
    chapter_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")

    bundle = await fact_service.build_continuity_bundle_async(
        session, chapter.project_id, chapter, purpose="draft"
    )
    return {
        "chapter_id": chapter_id,
        "continuity_context": bundle["context"],
        "context_stats": bundle["stats"],
    }


@router.post("/{chapter_id}/draft/stream")
async def stream_ai_draft(
    chapter_id: str,
    checkpoint_job_id: str | None = Query(None),
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    _ensure_chapter_writable(chapter)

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

    try:
        budget_service.ensure_budget(session, chapter.project_id, chapter.id)
    except budget_service.BudgetExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    draft_model = llm_gateway.resolve_model_name("draft")

    continuity_context = await fact_service.build_continuity_context_async(
        session, chapter.project_id, chapter, purpose="draft"
    )

    continuation_prefix, continuation_job_id, continuation_job_type = (
        _get_checkpoint_continuation(
            session, chapter, checkpoint_job_id, "draft_generate"
        )
    )

    if continuation_prefix:
        messages = DraftAgent.build_continue_messages(
            project=project,
            chapter=chapter,
            blueprint=blueprint_data,
            l1_markdown=l1.content_md or "",
            l2_markdown=l2.content_md or "",
            existing_content=continuation_prefix,
            continuity_context=continuity_context,
        )
    else:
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
            message="正在基于中断片段续写正文" if continuation_prefix else "正在流式生成正文",
            input_data={
                "blueprint_version_id": blueprint_version_id,
                "continued_from_job_id": continuation_job_id,
                "continued_from_job_type": continuation_job_type,
                "prefix_length": len(continuation_prefix),
            },
        )
        cancel_token.job_id = generation_job.id
    except Exception:
        generation_control.unregister(chapter_id, cancel_token)
        raise

    hub_session = generation_hub.create(
        chapter_id=chapter_id,
        job_id=generation_job.id,
        operation="draft",
        cancel_token=cancel_token,
        event_sink=lambda event_name, data: _record_generation_event(
            generation_job.id, event_name, data
        ),
    )
    if continuation_prefix:
        hub_session.content = continuation_prefix

    async def run_draft_generation() -> None:
        started = time.perf_counter()
        chunks: list[str] = []
        last_checkpoint_at = 0.0

        hub_session.publish(
            "start",
            {
                "chapter_id": chapter_id,
                "job_id": generation_job.id,
                "continued": bool(continuation_prefix),
            },
        )
        if continuation_prefix:
            hub_session.publish(
                "snapshot",
                {"text": continuation_prefix, "continued": True},
            )

        try:
            async for delta in llm_gateway.chat_stream(
                messages,
                temperature=0.85,
                max_tokens=generation_settings_service.get_main_output_tokens(),
                role="draft",
            ):
                cancel_token.raise_if_cancelled()
                chunks.append(delta)
                hub_session.append_content(delta)
                hub_session.publish("delta", {"text": delta})

                now = time.monotonic()
                if now - last_checkpoint_at >= 2.0:
                    _persist_generation_checkpoint(
                        generation_job.id, hub_session.content, "draft_streaming"
                    )
                    last_checkpoint_at = now

            cancel_token.raise_if_cancelled()
            generated_content = "".join(chunks)
            if continuation_prefix:
                content, appended_content = draft_service.build_continuation_content(
                    continuation_prefix,
                    generated_content,
                )
                if not appended_content.strip():
                    raise RuntimeError("模型仅重复了已有片段，未生成新的正文内容")
            else:
                content = generated_content.strip()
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
                    model_name=draft_model,
                    blueprint_version_id=blueprint_version_id,
                    continuation_job_id=continuation_job_id,
                    prefix_length=len(continuation_prefix),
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
                model_name=draft_model,
                messages=messages,
                response_content=content,
                usage=budget_service.estimate_usage(messages, content),
                latency_ms=latency_ms,
                status="success",
            )

            done_data = {
                "version_id": version_id,
                "version_no": version_no,
                "word_count": word_count,
                "job_id": generation_job.id,
                "continued": bool(continuation_prefix),
            }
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
            hub_session.publish("done", done_data)
        except generation_control.GenerationCancelled:
            _finish_generation_job(
                generation_job.id,
                "cancelled",
                message="正文生成已取消，未保存完整版本",
                partial_content=hub_session.content,
                checkpoint_phase="draft_cancelled",
            )
            hub_session.publish(
                "cancelled",
                {"message": "正文生成已取消，未保存完整版本。"},
            )
        except Exception as exc:  # noqa: BLE001 - 终态需要发送给所有订阅连接
            _finish_generation_job(
                generation_job.id,
                "failed",
                error=str(exc),
                partial_content=hub_session.content,
                checkpoint_phase="draft_failed",
            )
            latency_ms = int((time.perf_counter() - started) * 1000)
            record_model_trace(
                project_id=chapter.project_id,
                chapter_id=chapter_id,
                agent_name=DraftAgent.name,
                prompt_version=DraftAgent.prompt_version,
                model_name=draft_model,
                messages=messages,
                latency_ms=latency_ms,
                status="failed",
                error_message=str(exc),
            )
            hub_session.publish("error", {"message": str(exc)})
        finally:
            generation_control.unregister(chapter_id, cancel_token)

    hub_session.task = asyncio.create_task(run_draft_generation())
    return _generation_stream_response(hub_session)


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

    draft_version = review_service.get_current_content_version(session, chapter)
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

    # P1 分层审稿：确定性预检先跑；发现 blocker/major 且启用短路时直接返回预检报告。
    precheck_result = precheck_service.run_prechecks(
        session, project, chapter, draft_text, blueprint_data
    )
    precheck_issues = list(precheck_result.get("issues") or [])
    precheck_blocking = [
        issue for issue in precheck_issues
        if isinstance(issue, dict) and issue.get("severity") in {"blocker", "major"}
    ]
    precheck_config = generation_settings_service.get_precheck_config()
    if precheck_blocking and precheck_config.get("short_circuit_on_major", True):
        normalized = {
            "score": 60,
            "passed": False,
            "summary": (
                f"本地确定性预检发现 {len(precheck_blocking)} 项阻断/重要问题，"
                "本轮跳过模型审稿，先修复后再复审。"
            ),
            "issues": precheck_issues,
        }
        review = review_service.create_review(
            session,
            chapter=chapter,
            draft_version=draft_version,
            normalized=normalized,
            model_name="local_precheck",
        )
        result = review_service.review_to_dict(review)
        result["precheck_stats"] = precheck_result.get("stats") or {}
        result["skipped_model_review"] = True
        return result

    previous_review = session.exec(
        select(ChapterReview)
        .where(
            ChapterReview.chapter_id == chapter.id,
            ChapterReview.fix_version_id == draft_version.id,
        )
        .order_by(desc(ChapterReview.round_no))
    ).first()
    previous_blocking_issues: list[dict] = []
    if previous_review is not None:
        previous_blocking_issues = review_service.blocking_issue_view(
            review_service.review_to_dict(previous_review).get("issues") or []
        )

    continuity_context = await fact_service.build_continuity_context_async(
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
        previous_issues=previous_blocking_issues or None,
    )

    review_model = llm_gateway.resolve_model_name("review")
    escalation_model = llm_gateway.resolve_model_name("review", escalate=True)
    attempt_plan = [False]
    if escalation_model and escalation_model != review_model:
        attempt_plan.append(True)
    response_content = ""
    usage: dict = {}
    normalized = None
    last_error: Exception | None = None
    last_kind = "failed"
    started = time.perf_counter()
    for attempt_index, escalate in enumerate(attempt_plan):
        resolved_model = llm_gateway.resolve_model_name("review", escalate=escalate)
        started = time.perf_counter()
        try:
            budget_service.ensure_budget(session, chapter.project_id, chapter.id)
            response_content, usage = await llm_gateway.chat(
                messages,
                temperature=0.25,
                # 推理型模型（MiniMax M3 等）可能把大量额度用于 reasoning_content；
                # 审稿 JSON 本身很小，给推理留足余量，避免偶发 finish_reason=length；
                # 网关在推理耗尽额度时还会自动放宽上限重试一次。
                max_tokens=12000,
                json_mode=True,
                role="review",
                escalate=escalate,
            )
        except budget_service.BudgetExceededError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except Exception as exc:
            record_model_trace(
                project_id=chapter.project_id,
                chapter_id=chapter.id,
                agent_name=ReviewAgent.name,
                prompt_version=ReviewAgent.prompt_version,
                model_name=resolved_model,
                messages=messages,
                latency_ms=int((time.perf_counter() - started) * 1000),
                status="failed",
                error_message=str(exc),
            )
            last_error = exc
            last_kind = "failed"
            if attempt_index + 1 < len(attempt_plan):
                continue
            raise HTTPException(status_code=502, detail=f"审稿模型调用失败：{exc}") from exc

        review_config = review_config_service.get_review_config(project)
        try:
            parsed = OutlineAgent.parse_json(response_content)
            normalized = review_service.normalize_review(
                parsed,
                ignored_categories=review_config["ignored_categories"],
                severity_overrides=review_config["severity_overrides"],
            )
            normalized = review_service.reconcile_length_issues(
                normalized,
                draft_text,
                resolve_word_bounds(blueprint_data, chapter, project),
            )
            normalized = review_service.merge_precheck_issues(
                normalized, precheck_issues
            )
        except (OutlineParseError, ValueError) as exc:
            record_model_trace(
                project_id=chapter.project_id,
                chapter_id=chapter.id,
                agent_name=ReviewAgent.name,
                prompt_version=ReviewAgent.prompt_version,
                model_name=usage.get("_model") or resolved_model,
                messages=messages,
                response_content=response_content,
                latency_ms=int((time.perf_counter() - started) * 1000),
                status="parse_error",
                error_message=str(exc),
            )
            last_error = exc
            last_kind = "parse_error"
            if attempt_index + 1 < len(attempt_plan):
                continue
            raise HTTPException(status_code=502, detail=f"审稿结果解析失败：{exc}") from exc
        break

    if normalized is None:
        if last_kind == "parse_error":
            raise HTTPException(status_code=502, detail=f"审稿结果解析失败：{last_error}")
        raise HTTPException(status_code=502, detail=f"审稿模型调用失败：{last_error}")

    first_latency_ms = int((time.perf_counter() - started) * 1000)
    first_model = usage.get("_model") or llm_gateway.resolve_model_name("review")
    normalized, final_model, consensus_meta = await review_consensus_service.maybe_recheck_near_pass(
        session,
        project=project,
        chapter=chapter,
        draft_text=draft_text,
        blueprint=blueprint_data,
        l1_markdown=l1.content_md or "",
        l2_markdown=l2.content_md or "",
        continuity_context=continuity_context,
        previous_issues=previous_blocking_issues or None,
        normalized=normalized,
        precheck_issues=precheck_issues,
        model_name=first_model,
    )
    review = review_service.create_review(
        session,
        chapter=chapter,
        draft_version=draft_version,
        normalized=normalized,
        model_name=final_model,
        meta={"consensus_recheck": consensus_meta} if consensus_meta else None,
    )

    record_model_trace(
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        agent_name=ReviewAgent.name,
        prompt_version=ReviewAgent.prompt_version,
        model_name=first_model,
        messages=messages,
        response_content=response_content,
        usage=usage,
        latency_ms=first_latency_ms,
        status="success",
    )

    result = review_service.review_to_dict(review)
    result["precheck_stats"] = precheck_result.get("stats") or {}
    result["skipped_model_review"] = False
    if consensus_meta is not None:
        result["consensus_recheck"] = consensus_meta
    if previous_blocking_issues:
        issue_closure = review_service.build_issue_closure(
            previous_blocking_issues,
            result.get("issues") or [],
            normalized.get("previous_issue_checks") or [],
        )
        result["issue_closure"] = issue_closure
    if review.passed:
        try:
            result["auto_digest"] = await chapter_digest_service.digest_passed_chapter(
                session, chapter, reason="manual_review_passed"
            )
        except Exception as exc:  # noqa: BLE001 - 自动沉淀失败不影响审稿结果
            result["auto_digest"] = {
                "chapter_id": chapter.id,
                "ok": False,
                "errors": [str(exc)],
            }
    return result


@router.post("/{chapter_id}/fix/stream")
async def fix_chapter_stream(
    chapter_id: str,
    checkpoint_job_id: str | None = Query(None),
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    _ensure_chapter_writable(chapter)

    draft_version = review_service.get_current_content_version(session, chapter)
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
    review_data = review_service.build_fix_review_view(
        review_data, generation_settings_service.get_repair_view_chars()
    )

    project = session.get(Project, chapter.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    try:
        budget_service.ensure_budget(session, chapter.project_id, chapter.id)
    except budget_service.BudgetExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    fix_model = llm_gateway.resolve_model_name("fix")

    continuity_context = await fact_service.build_continuity_context_async(
        session, chapter.project_id, chapter, purpose="polish"
    )
    (
        continuation_prefix,
        continuation_job_id,
        continuation_job_type,
    ) = _get_checkpoint_continuation(
        session,
        chapter,
        checkpoint_job_id,
        {"fix_generate", "auto_fix_generate"},
    )
    if continuation_prefix:
        messages = ReviewAgent.build_fix_continue_messages(
            project=project,
            chapter=chapter,
            draft=draft_text,
            blueprint=blueprint_data,
            review=review_data,
            existing_content=continuation_prefix,
            continuity_context=continuity_context,
        )
    else:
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
                "continued_from_job_id": continuation_job_id,
                "continued_from_job_type": continuation_job_type,
                "prefix_length": len(continuation_prefix),
            },
        )
        cancel_token.job_id = generation_job.id
    except Exception:
        generation_control.unregister(chapter_id, cancel_token)
        raise

    hub_session = generation_hub.create(
        chapter_id=chapter_id,
        job_id=generation_job.id,
        operation="fix",
        cancel_token=cancel_token,
        event_sink=lambda event_name, data: _record_generation_event(
            generation_job.id, event_name, data
        ),
    )
    if continuation_prefix:
        hub_session.content = continuation_prefix

    async def run_fix_generation() -> None:
        started = time.perf_counter()
        chunks: list[str] = []
        last_checkpoint_at = 0.0
        hub_session.publish(
            "start",
            {
                "chapter_id": chapter_id,
                "review_id": review_id,
                "job_id": generation_job.id,
                "continued": bool(continuation_prefix),
            },
        )
        if continuation_prefix:
            hub_session.publish(
                "snapshot",
                {"text": continuation_prefix, "continued": True},
            )

        try:
            async for delta in llm_gateway.chat_stream(
                messages,
                temperature=0.7,
                max_tokens=generation_settings_service.get_main_output_tokens(),
                role="fix",
            ):
                cancel_token.raise_if_cancelled()
                chunks.append(delta)
                hub_session.append_content(delta)
                hub_session.publish("delta", {"text": delta})

                now = time.monotonic()
                if now - last_checkpoint_at >= 2.0:
                    _persist_generation_checkpoint(
                        generation_job.id, hub_session.content, "fix_streaming"
                    )
                    last_checkpoint_at = now

            cancel_token.raise_if_cancelled()
            generated_content = "".join(chunks)
            if continuation_prefix:
                content, appended_content = draft_service.build_continuation_content(
                    continuation_prefix,
                    generated_content,
                )
                if not appended_content.strip():
                    raise RuntimeError("模型仅重复了已有修复片段，未生成新的内容")
            else:
                content = generated_content.strip()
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
                    model_name=fix_model,
                    review_id=review_id,
                    blueprint_version_id=blueprint_version_id,
                    continuation_job_id=continuation_job_id,
                    continuation_job_type=continuation_job_type,
                    prefix_length=len(continuation_prefix),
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
                model_name=fix_model,
                messages=messages,
                response_content=content,
                usage=budget_service.estimate_usage(messages, content),
                latency_ms=int((time.perf_counter() - started) * 1000),
                status="success",
            )

            done_data = {
                "version_id": version_id,
                "version_no": version_no,
                "word_count": word_count,
                "review_id": review_id,
                "job_id": generation_job.id,
                "continued": bool(continuation_prefix),
            }
            _finish_generation_job(
                generation_job.id,
                "succeeded",
                result={
                    "version_id": version_id,
                    "version_no": version_no,
                    "word_count": word_count,
                    "review_id": review_id,
                    "continued_from_job_id": continuation_job_id,
                    "continued_from_job_type": continuation_job_type,
                    "prefix_length": len(continuation_prefix),
                },
                message=f"修复稿已保存为 v{version_no}",
            )
            hub_session.publish("done", done_data)
        except generation_control.GenerationCancelled:
            _finish_generation_job(
                generation_job.id,
                "cancelled",
                message="修复生成已取消，未保存新的修复版本",
                partial_content=hub_session.content,
                checkpoint_phase="fix_cancelled",
            )
            hub_session.publish(
                "cancelled",
                {"message": "修复生成已取消，未保存新的修复版本。"},
            )
        except Exception as exc:  # noqa: BLE001 - 终态需要发送给所有订阅连接
            _finish_generation_job(
                generation_job.id,
                "failed",
                error=str(exc),
                partial_content=hub_session.content,
                checkpoint_phase="fix_failed",
            )
            record_model_trace(
                project_id=chapter.project_id,
                chapter_id=chapter_id,
                agent_name="fix_agent",
                prompt_version=FIX_PROMPT_VERSION,
                model_name=fix_model,
                messages=messages,
                latency_ms=int((time.perf_counter() - started) * 1000),
                status="failed",
                error_message=str(exc),
            )
            hub_session.publish("error", {"message": str(exc)})
        finally:
            generation_control.unregister(chapter_id, cancel_token)

    hub_session.task = asyncio.create_task(run_fix_generation())
    return _generation_stream_response(hub_session)


@router.post("/{chapter_id}/polish", response_model=ChapterPolishResponse)
async def polish_chapter(
    chapter_id: str,
    payload: ChapterPolishRequest | None = None,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    _ensure_chapter_writable(chapter)

    latest_version = review_service.get_latest_content_version(session, chapter_id)
    draft_text = (latest_version.content_md or "").strip() if latest_version else ""
    if not draft_text:
        raise HTTPException(status_code=400, detail="当前章节没有可润色的正文")

    project = session.get(Project, chapter.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    material_id = payload.material_id if payload else None
    instruction = ((payload.instruction if payload else None) or "").strip() or None
    try:
        material_section, material_stats = (
            materials_service.build_polish_materials_context(
                session,
                chapter.project_id,
                material_id=material_id,
                max_chars=1800,
                chapter=chapter,
            )
        )
    except materials_service.MaterialError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    continuity_context = await fact_service.build_continuity_context_async(
        session, chapter.project_id, chapter
    )
    blueprint_version = _latest_blueprint_version(session, chapter_id)
    blueprint_data = _blueprint_read(chapter, blueprint_version).blueprint or {}
    messages = MaterialsAgent.build_polish_messages(
        project=project,
        chapter=chapter,
        draft=draft_text,
        blueprint=blueprint_data,
        instruction=instruction,
        material_context=material_section,
        continuity_context=continuity_context,
    )

    started = time.perf_counter()
    try:
        raw_content, usage = await llm_gateway.chat(
            messages,
            temperature=0.55,
            max_tokens=generation_settings_service.get_main_output_tokens(),
        )
    except ModelNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 模型调用失败需记录并转成可读提示
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter_id,
            agent_name=MaterialsAgent.name,
            prompt_version=POLISH_PROMPT_VERSION,
            messages=messages,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="failed",
            error_message=str(exc),
        )
        raise HTTPException(status_code=502, detail=f"润色模型调用失败：{exc}") from exc
    latency_ms = int((time.perf_counter() - started) * 1000)

    content = (raw_content or "").strip()
    if content.startswith("```"):
        content = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", content)
        if content.rstrip().endswith("```"):
            content = content.rstrip()[:-3].rstrip()
    if not content:
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter_id,
            agent_name=MaterialsAgent.name,
            prompt_version=POLISH_PROMPT_VERSION,
            messages=messages,
            response_content=raw_content,
            usage=usage,
            latency_ms=latency_ms,
            status="parse_error",
            error_message="模型未返回有效正文",
        )
        raise HTTPException(status_code=502, detail="模型未返回有效正文，请重试。")
    if content.strip() == draft_text.strip():
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter_id,
            agent_name=MaterialsAgent.name,
            prompt_version=POLISH_PROMPT_VERSION,
            messages=messages,
            response_content=raw_content,
            usage=usage,
            latency_ms=latency_ms,
            status="success",
        )
        raise HTTPException(
            status_code=409,
            detail="润色后的正文与当前正文一致，未生成新版本。请调整润色要求或润色模板后重试。",
        )

    version = draft_service.save_generated_content(
        session,
        chapter,
        content,
        kind="ai_polished",
        label_prefix="AI 润色稿",
        generator=MaterialsAgent.name,
        prompt_version=POLISH_PROMPT_VERSION,
        model_name=llm_gateway.model,
        metadata={
            "material_id": material_id,
            "material_titles": list(material_stats.get("titles", [])),
            "instruction": instruction,
            "source_version_id": latest_version.id if latest_version else None,
            "source_version_no": latest_version.version_no if latest_version else None,
        },
    )
    record_model_trace(
        project_id=chapter.project_id,
        chapter_id=chapter_id,
        agent_name=MaterialsAgent.name,
        prompt_version=POLISH_PROMPT_VERSION,
        messages=messages,
        response_content=raw_content,
        usage=usage,
        latency_ms=latency_ms,
        status="success",
    )
    titles = list(material_stats.get("titles", []))
    stages = list(material_stats.get("stages", []))
    return {
        "version": version,
        "content_md": content,
        "word_count": draft_service.count_words(content),
        "material_title": titles[0] if titles else None,
        "material_stage": stages[0] if stages else None,
    }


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
    _ensure_chapter_writable(chapter)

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

    hub_session = generation_hub.create(
        chapter_id=chapter_id,
        job_id=generation_job.id,
        operation="auto_fix",
        cancel_token=cancel_token,
        event_sink=lambda event_name, data: _record_generation_event(
            generation_job.id, event_name, data
        ),
    )

    async def run_auto_fix_generation() -> None:
        terminal_error: str | None = None
        done_data: dict | None = None
        last_checkpoint_at = 0.0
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
                if event == "delta" and isinstance(data, dict):
                    hub_session.append_content(data.get("text", ""))
                    now = time.monotonic()
                    if now - last_checkpoint_at >= 2.0:
                        _persist_generation_checkpoint(
                            generation_job.id,
                            hub_session.content,
                            "auto_fix_streaming",
                        )
                        last_checkpoint_at = now
                if event == "error":
                    terminal_error = (
                        data.get("message") if isinstance(data, dict) else str(data)
                    )
                if event == "done" and isinstance(data, dict):
                    done_data = data
                hub_session.publish(event, data)

            if terminal_error:
                _finish_generation_job(
                    generation_job.id,
                    "failed",
                    error=terminal_error,
                    partial_content=hub_session.content,
                    checkpoint_phase="auto_fix_failed",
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
                partial_content=hub_session.content,
                checkpoint_phase="auto_fix_cancelled",
            )
            hub_session.publish(
                "cancelled",
                {"message": "自动审稿修复已取消；已完成的修复版本会保留。"},
            )
        except Exception as exc:  # noqa: BLE001 - 终态需要发送给所有订阅连接
            _finish_generation_job(
                generation_job.id,
                "failed",
                error=str(exc),
                partial_content=hub_session.content,
                checkpoint_phase="auto_fix_failed",
            )
            hub_session.publish("error", {"message": str(exc)})
        finally:
            generation_control.unregister(chapter_id, cancel_token)

    hub_session.task = asyncio.create_task(run_auto_fix_generation())
    return _generation_stream_response(hub_session)


@router.get("/{chapter_id}/generation")
def get_active_generation(chapter_id: str):
    session = generation_hub.get_active(chapter_id)
    if session is None:
        return {"active": False}
    return {
        "active": True,
        "chapter_id": chapter_id,
        "job_id": session.job_id,
        "operation": session.operation,
        "status": session.status,
        "content_length": len(session.content),
    }


@router.get("/{chapter_id}/generation/stream")
async def reconnect_generation_stream(chapter_id: str):
    session = generation_hub.get(chapter_id)
    if session is None:
        raise HTTPException(status_code=404, detail="当前没有可接回的生成会话")
    return _generation_stream_response(session)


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


@router.get(
    "/{chapter_id}/versions/compare",
    response_model=VersionCompareRead,
)
def compare_chapter_versions(
    chapter_id: str,
    left_version_id: str = Query(..., min_length=1),
    right_version_id: str = Query(..., min_length=1),
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    def load_content_version(version_id: str, role_label: str) -> ChapterVersion:
        version = session.get(ChapterVersion, version_id)
        if version is None or version.chapter_id != chapter_id:
            raise HTTPException(status_code=404, detail=f"{role_label}版本不存在")
        if version.kind not in review_service.CONTENT_VERSION_KINDS:
            raise HTTPException(status_code=400, detail=f"{role_label}不是正文版本，无法对比")
        return version

    left = load_content_version(left_version_id, "左侧")
    right = load_content_version(right_version_id, "右侧")
    compared = version_diff_service.compare_texts(left.content_md, right.content_md)

    def version_info(version: ChapterVersion) -> dict:
        content = version.content_md or ""
        return {
            "id": version.id,
            "version_no": version.version_no,
            "label": version.label,
            "kind": version.kind,
            "created_at": version.created_at,
            "word_count": count_words(content),
            "char_count": len(content),
            "content_md": content,
        }

    return {
        "chapter_id": chapter_id,
        "left": version_info(left),
        "right": version_info(right),
        "stats": compared["stats"],
        "blocks": compared["blocks"],
    }


@router.get(
    "/{chapter_id}/versions/{version_id}",
    response_model=ChapterVersionRead,
)
def get_chapter_version(
    chapter_id: str,
    version_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    version = session.get(ChapterVersion, version_id)
    if version is None or version.chapter_id != chapter_id:
        raise HTTPException(status_code=404, detail="版本不存在")
    return version


@router.post(
    "/{chapter_id}/versions/{version_id}/restore",
    response_model=ChapterVersionRead,
)
def restore_chapter_version(
    chapter_id: str,
    version_id: str,
    session: Session = Depends(get_session),
):
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    _ensure_chapter_writable(chapter)
    _ensure_chapter_not_running(session, chapter_id)

    source_version = session.get(ChapterVersion, version_id)
    if (
        source_version is None
        or source_version.chapter_id != chapter_id
        or source_version.kind not in review_service.CONTENT_VERSION_KINDS
        or not (source_version.content_md or "").strip()
    ):
        raise HTTPException(status_code=404, detail="没有可恢复的正文版本")

    latest = session.exec(
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id == chapter_id)
        .order_by(desc(ChapterVersion.version_no))
    ).first()
    next_version_no = (latest.version_no + 1) if latest else 1
    content_md = source_version.content_md or ""
    content_hash = hashlib.sha256(content_md.encode("utf-8")).hexdigest()

    restored_version = ChapterVersion(
        chapter_id=chapter_id,
        version_no=next_version_no,
        parent_version_id=latest.id if latest else None,
        kind="manual_save",
        label=f"恢复自 v{source_version.version_no}",
        content_md=content_md,
        content_hash=content_hash,
        source="manual",
        structured_json=json.dumps(
            {
                "generator": "version_restore",
                "restored_from_version_id": source_version.id,
                "restored_from_version_no": source_version.version_no,
            },
            ensure_ascii=False,
        ),
    )

    chapter.word_count = count_words(content_md)
    chapter.current_version_id = restored_version.id
    chapter.updated_at = datetime.now(timezone.utc)
    if chapter.status in {
        "planned",
        "blueprint_generating",
        "blueprint_waiting_user",
        "ready_for_draft",
    }:
        chapter.status = "draft_ready"

    session.add(restored_version)
    session.add(chapter)
    session.commit()
    session.refresh(restored_version)
    return restored_version
