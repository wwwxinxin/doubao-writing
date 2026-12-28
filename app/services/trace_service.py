from __future__ import annotations

import json
from typing import Any

from app.database import engine
from app.models import ModelTrace
from sqlmodel import Session


def _json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        return str(value)


def record_model_trace(
    *,
    project_id: str,
    agent_name: str,
    messages: list[dict[str, str]],
    prompt_version: str = "v1",
    response_content: str | None = None,
    usage: dict[str, Any] | None = None,
    latency_ms: int | None = None,
    status: str = "success",
    error_message: str | None = None,
    chapter_id: str | None = None,
    job_id: str | None = None,
    model_name: str | None = None,
) -> None:
    """独立事务记录模型调用，避免主业务回滚时丢失错误现场。"""
    effective_model = model_name or (usage or {}).get("_model") or None
    trace = ModelTrace(
        project_id=project_id,
        chapter_id=chapter_id,
        job_id=job_id,
        agent_name=agent_name,
        prompt_version=prompt_version,
        model_name=effective_model,
        request_json=_json(messages),
        response_json=response_content,
        input_tokens=(usage or {}).get("prompt_tokens"),
        output_tokens=(usage or {}).get("completion_tokens"),
        latency_ms=latency_ms,
        status=status,
        error_message=error_message,
    )

    with Session(engine) as session:
        session.add(trace)
        session.commit()
