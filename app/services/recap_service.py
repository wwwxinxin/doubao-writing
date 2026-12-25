from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from app.agents.recap_agent import RecapAgent
from app.llm.gateway import llm_gateway
from app.models import Chapter
from app.services.trace_service import record_model_trace


class RecapGenerationError(RuntimeError):
    def __init__(self, message: str, *, status: str = "failed") -> None:
        super().__init__(message)
        self.status = status


@dataclass
class GeneratedRecap:
    recap: str
    model_name: str | None
    prompt_version: str
    usage: dict[str, Any]
    latency_ms: int


async def generate_recap_draft(chapter: Chapter, content: str) -> GeneratedRecap:
    """调用模型生成章节回顾草稿，并记录成功/失败 Trace。"""
    messages = RecapAgent.build_messages(chapter, content)
    started = time.perf_counter()

    try:
        response_content, usage = await llm_gateway.chat(
            messages,
            temperature=0.2,
            max_tokens=900,
        )
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter.id,
            agent_name=RecapAgent.name,
            prompt_version=RecapAgent.prompt_version,
            messages=messages,
            latency_ms=latency_ms,
            status="failed",
            error_message=str(exc),
        )
        raise RecapGenerationError(str(exc), status="failed") from exc

    latency_ms = int((time.perf_counter() - started) * 1000)
    recap = RecapAgent.normalize_recap(response_content)

    if not recap:
        record_model_trace(
            project_id=chapter.project_id,
            chapter_id=chapter.id,
            agent_name=RecapAgent.name,
            prompt_version=RecapAgent.prompt_version,
            messages=messages,
            response_content=response_content,
            latency_ms=latency_ms,
            status="parse_error",
            error_message="模型未返回有效回顾内容",
        )
        raise RecapGenerationError("模型未返回有效回顾内容", status="parse_error")

    record_model_trace(
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        agent_name=RecapAgent.name,
        prompt_version=RecapAgent.prompt_version,
        messages=messages,
        response_content=response_content,
        usage=usage,
        latency_ms=latency_ms,
        status="success",
    )

    return GeneratedRecap(
        recap=recap,
        model_name=llm_gateway.model,
        prompt_version=RecapAgent.prompt_version,
        usage=usage,
        latency_ms=latency_ms,
    )
