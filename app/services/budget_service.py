from __future__ import annotations

from typing import Any

from sqlalchemy import func
from sqlmodel import Session, select

from app.models import ModelTrace
from app.services import generation_settings_service


def estimate_usage(
    messages: list[dict[str, str]] | None, output_text: str = ""
) -> dict[str, int]:
    """流式调用没有 usage 时按字符数粗略估算，让预算统计覆盖正文生成调用。"""
    prompt_chars = sum(len(str(item.get("content") or "")) for item in (messages or []))
    return {
        "prompt_tokens": max(1, prompt_chars),
        "completion_tokens": max(0, len(output_text or "")),
        "_estimated": 1,
    }


class BudgetExceededError(RuntimeError):
    """项目或单章 token 预算已用尽，暂停新的模型调用。"""


def _token_sum(session: Session, project_id: str, chapter_id: str | None = None) -> int:
    statement = select(
        func.coalesce(func.sum(ModelTrace.input_tokens), 0),
        func.coalesce(func.sum(ModelTrace.output_tokens), 0),
    ).where(ModelTrace.project_id == project_id)
    if chapter_id is not None:
        statement = statement.where(ModelTrace.chapter_id == chapter_id)
    row = session.exec(statement).one()
    return int(row[0] or 0) + int(row[1] or 0)


def get_usage_totals(session: Session, project_id: str) -> dict[str, int]:
    return {
        "project_tokens": _token_sum(session, project_id),
    }


def check_budget(
    session: Session,
    project_id: str,
    chapter_id: str | None = None,
    *,
    estimated_tokens: int = 0,
) -> dict[str, Any]:
    limits = generation_settings_service.get_budget_config()
    project_limit = int(limits.get("project_token_budget") or 0)
    chapter_limit = int(limits.get("chapter_token_budget") or 0)
    project_used = _token_sum(session, project_id)
    chapter_used = _token_sum(session, project_id, chapter_id) if chapter_id else 0
    estimated = max(0, int(estimated_tokens or 0))

    reason = ""
    scope = ""
    if project_limit > 0:
        remaining = max(0, project_limit - project_used)
        if project_used >= project_limit or (estimated and estimated > remaining):
            scope = "project"
            reason = (
                f"项目 token 预算已用尽：已用 {project_used} / 上限 {project_limit}。"
                "请到“生成参数”调高项目 token 预算、切换更省的模型，或重置预算后再继续。"
            )
    if not reason and chapter_id and chapter_limit > 0:
        remaining = max(0, chapter_limit - chapter_used)
        if chapter_used >= chapter_limit or (estimated and estimated > remaining):
            scope = "chapter"
            reason = (
                f"本章 token 预算已用尽：已用 {chapter_used} / 上限 {chapter_limit}。"
                "请到“生成参数”调高单章 token 预算，或新建一章继续。"
            )

    return {
        "allowed": not reason,
        "reason": reason,
        "scope": scope,
        "project_used": project_used,
        "project_limit": project_limit,
        "project_remaining": max(0, project_limit - project_used) if project_limit > 0 else None,
        "chapter_used": chapter_used if chapter_id else None,
        "chapter_limit": chapter_limit if chapter_id else None,
        "chapter_remaining": (
            max(0, chapter_limit - chapter_used) if chapter_id and chapter_limit > 0 else None
        ),
    }


def ensure_budget(
    session: Session,
    project_id: str,
    chapter_id: str | None = None,
    *,
    estimated_tokens: int = 0,
) -> dict[str, Any]:
    result = check_budget(
        session,
        project_id,
        chapter_id,
        estimated_tokens=estimated_tokens,
    )
    if not result["allowed"]:
        raise BudgetExceededError(result["reason"])
    return result