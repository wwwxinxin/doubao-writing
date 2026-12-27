from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any

from sqlmodel import Session, desc, select

from app.agents.blueprint_agent import BLUEPRINT_PROMPT_VERSION, BlueprintAgent
from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.database import engine
from app.llm.gateway import llm_gateway
from app.models import Chapter, ChapterVersion, Job, Outline, Project
from app.services import inspiration_service, job_service, setting_service
from app.services.trace_service import record_model_trace


class BlueprintValidationError(ValueError):
    pass


def get_approved_outline(
    session: Session,
    project_id: str,
    level: str,
) -> Outline | None:
    statement = (
        select(Outline)
        .where(
            Outline.project_id == project_id,
            Outline.level == level,
            Outline.status == "approved",
            Outline.locked.is_(True),
        )
        .order_by(desc(Outline.version_no))
    )
    return session.exec(statement).first()


def validate_blueprint(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not data:
        raise BlueprintValidationError("蓝图必须是非空 JSON 对象")

    summary = str(data.get("summary") or "").strip()
    scenes = data.get("scenes")

    if not summary and not (isinstance(scenes, list) and scenes):
        raise BlueprintValidationError("蓝图至少需要包含 summary 或 scenes")

    if scenes is not None and not isinstance(scenes, list):
        raise BlueprintValidationError("scenes 必须是数组")

    if "function_type" in data:
        from app.services.rhythm_service import normalize_function_type

        normalized_data = dict(data)
        normalized_data["function_type"] = normalize_function_type(data.get("function_type"))
        data = normalized_data

    return data


def save_blueprint_version(
    session: Session,
    chapter: Chapter,
    blueprint: dict[str, Any],
    *,
    source: str,
    model_name: str | None = None,
    prompt_version: str = BLUEPRINT_PROMPT_VERSION,
) -> ChapterVersion:
    blueprint = validate_blueprint(blueprint)
    content_md = BlueprintAgent.render_markdown(blueprint)
    content_hash = hashlib.sha256(content_md.encode("utf-8")).hexdigest()

    last_version = session.exec(
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id == chapter.id)
        .order_by(desc(ChapterVersion.version_no))
    ).first()
    version_no = (last_version.version_no + 1) if last_version else 1

    version = ChapterVersion(
        chapter_id=chapter.id,
        version_no=version_no,
        parent_version_id=last_version.id if last_version else None,
        kind="blueprint",
        label=f"{'AI' if source == 'ai' else '手动'}蓝图 v{version_no}",
        content_md=content_md,
        content_hash=content_hash,
        source=source,
        model_name=model_name,
        prompt_version=prompt_version,
        structured_json=json.dumps(blueprint, ensure_ascii=False),
        created_by="local",
    )
    session.add(version)

    chapter.blueprint_json = json.dumps(blueprint, ensure_ascii=False)
    chapter.blueprint_status = "draft"
    if chapter.status in {"planned", "blueprint_generating"} and not chapter.current_version_id:
        chapter.status = "blueprint_waiting_user"

    session.add(chapter)
    session.commit()
    session.refresh(version)
    session.refresh(chapter)
    return version


def run_blueprint_job(job_id: str) -> None:
    """后台执行蓝图生成。每个任务使用独立数据库会话，便于后续接入独立 Worker。"""
    with Session(engine) as session:
        job = session.get(Job, job_id)
        if job is None or job.status != "queued":
            return

        chapter = session.get(Chapter, job.chapter_id) if job.chapter_id else None
        project = session.get(Project, job.project_id)
        if chapter is None or project is None:
            job_service.mark_failed(session, job, "章节或项目不存在", "NOT_FOUND")
            return

        job_service.mark_running(session, job, "正在读取已批准大纲")

        l1 = get_approved_outline(session, project.id, "L1")
        l2 = get_approved_outline(session, project.id, "L2")
        if l1 is None or l2 is None:
            error = "请先批准 L1 总纲和 L2 卷纲，再生成章节蓝图"
            record_model_trace(
                project_id=project.id,
                chapter_id=chapter.id,
                job_id=job.id,
                agent_name=BlueprintAgent.name,
                prompt_version=BlueprintAgent.prompt_version,
                messages=[],
                status="failed",
                error_message=error,
            )
            job_service.mark_failed(session, job, error, "OUTLINE_NOT_APPROVED")
            return

        setting_context = setting_service.build_settings_context(
            session, project.id, chapter, max_chars=2200
        )
        messages = BlueprintAgent.build_messages(
            project=project,
            chapter=chapter,
            l1_markdown=l1.content_md or "",
            l2_markdown=l2.content_md or "",
            setting_context=setting_context,
            volume_goal_context=inspiration_service.build_chapter_volume_goal_context(
                session, chapter
            ),
        )

        job_service.mark_progress(session, job, 35, "模型正在生成施工蓝图")
        started_at = time.perf_counter()
        try:
            content, usage = asyncio.run(
                llm_gateway.chat(
                    messages,
                    temperature=0.55,
                    max_tokens=8000,
                    json_mode=True,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 后台任务需要落库所有模型异常
            record_model_trace(
                project_id=project.id,
                chapter_id=chapter.id,
                job_id=job.id,
                agent_name=BlueprintAgent.name,
                prompt_version=BlueprintAgent.prompt_version,
                messages=messages,
                latency_ms=int((time.perf_counter() - started_at) * 1000),
                status="failed",
                error_message=str(exc),
            )
            job_service.mark_failed(session, job, exc, "MODEL_REQUEST_FAILED")
            return

        record_model_trace(
            project_id=project.id,
            chapter_id=chapter.id,
            job_id=job.id,
            agent_name=BlueprintAgent.name,
            prompt_version=BlueprintAgent.prompt_version,
            messages=messages,
            response_content=content,
            usage=usage,
            latency_ms=int((time.perf_counter() - started_at) * 1000),
            status="success",
        )

        job_service.mark_progress(session, job, 75, "正在校验并保存蓝图版本")
        try:
            blueprint = OutlineAgent.parse_json(content)
            blueprint["chapter_no"] = chapter.chapter_no
            if not blueprint.get("title"):
                blueprint["title"] = chapter.title
            version = save_blueprint_version(
                session,
                chapter,
                blueprint,
                source="ai",
                model_name=llm_gateway.model,
            )
        except (OutlineParseError, BlueprintValidationError, json.JSONDecodeError) as exc:
            job_service.mark_failed(session, job, exc, "BLUEPRINT_PARSE_FAILED")
            return

        job_service.mark_succeeded(
            session,
            job,
            {
                "chapter_id": chapter.id,
                "blueprint_version_id": version.id,
                "blueprint_status": chapter.blueprint_status,
            },
            "蓝图生成完成，等待人工确认",
        )
