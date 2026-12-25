from __future__ import annotations

import time
from typing import Any

from sqlmodel import Session

from app.agents.fact_agent import FactAgent
from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.llm.gateway import llm_gateway
from app.models import Chapter
from app.services import fact_service, review_service
from app.services.trace_service import record_model_trace


class FactExtractionError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


async def extract_and_persist_chapter_facts(
    session: Session,
    chapter: Chapter,
) -> dict[str, Any]:
    """从章节最新正文提取事实并落库；单章接口和批量任务共用。"""
    version = review_service.get_latest_content_version(session, chapter.id)
    content = (version.content_md or "").strip() if version else ""
    if not content:
        raise FactExtractionError("当前章节没有可抽取事实的正文", status_code=400)

    messages = FactAgent.build_extract_messages(chapter, content)
    started = time.perf_counter()

    try:
        response_content, usage = await llm_gateway.chat(
            messages,
            temperature=0.15,
            max_tokens=3000,
            json_mode=True,
        )
    except Exception as exc:  # noqa: BLE001 - 统一记录后交给路由/批处理决定
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter.id,
            agent_name=FactAgent.name,
            prompt_version=FactAgent.prompt_version,
            messages=messages,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="failed",
            error_message=str(exc),
        )
        raise FactExtractionError(f"事实抽取失败：{exc}") from exc

    try:
        parsed = OutlineAgent.parse_json(response_content)
        events = fact_service.normalize_events(parsed.get("events", []))
    except (OutlineParseError, AttributeError) as exc:
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter.id,
            agent_name=FactAgent.name,
            prompt_version=FactAgent.prompt_version,
            messages=messages,
            response_content=response_content,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="parse_error",
            error_message=str(exc),
        )
        raise FactExtractionError(f"事实结果解析失败：{exc}") from exc

    created_facts = fact_service.create_facts(
        session,
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        chapter_version_id=version.id if version else None,
        events=events,
    )

    record_model_trace(
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        agent_name=FactAgent.name,
        prompt_version=FactAgent.prompt_version,
        messages=messages,
        response_content=response_content,
        usage=usage,
        latency_ms=int((time.perf_counter() - started) * 1000),
        status="success",
    )

    return {
        "chapter_version_id": version.id if version else None,
        "model_event_count": len(events),
        "created_count": len(created_facts),
    }
