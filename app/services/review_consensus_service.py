"""审稿一致性加固：接近通过线的模型审稿二次复判。

只处理模型审稿结果“差一点通过”（未通过、恰好 1 个 blocker/major、评分 >= 75，
且本地确定性预检没有 blocker/major）的情况。用同角色、低温度做一次独立复核：
二次复核通过则采纳复核结论；仍不通过或复核异常则保留首次结论，不影响主流程。
"""

from __future__ import annotations

import time
from typing import Any

from sqlmodel import Session

from app.agents.base import resolve_word_bounds
from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.agents.review_agent import ReviewAgent
from app.llm.gateway import llm_gateway
from app.models import Chapter, Project
from app.services import (
    budget_service,
    generation_settings_service,
    review_config_service,
    review_service,
    trace_service,
)

CONSENSUS_TEMPERATURE = 0.05
CONSENSUS_PASS_MIN_SCORE = 80


async def maybe_recheck_near_pass(
    session: Session,
    *,
    project: Project,
    chapter: Chapter,
    draft_text: str,
    blueprint: dict[str, Any],
    l1_markdown: str,
    l2_markdown: str,
    continuity_context: str,
    previous_issues: list[dict[str, Any]] | None,
    normalized: dict[str, Any],
    precheck_issues: list[dict[str, Any]],
    model_name: str,
) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
    """满足条件时执行一次二次复判，返回 (最终结果, 最终模型名, 复判元数据)。

    复判元数据仅在触发（或尝试触发）时返回；未触发返回 ``None``。
    """
    if not review_service.should_consensus_recheck(normalized, precheck_issues):
        return normalized, model_name, None
    if not generation_settings_service.is_review_consensus_enabled():
        return normalized, model_name, None

    first_score = int(normalized.get("score") or 0)
    first_blocking = review_service.count_blocking_issues(normalized.get("issues"))
    meta: dict[str, Any] = {
        "triggered": True,
        "outcome": "error",
        "first_score": first_score,
        "first_blocking_count": first_blocking,
        "recheck_score": None,
        "recheck_blocking_count": None,
        "model_name": None,
        "note": "",
    }

    messages = ReviewAgent.build_review_messages(
        project=project,
        chapter=chapter,
        draft=draft_text,
        blueprint=blueprint,
        l1_markdown=l1_markdown,
        l2_markdown=l2_markdown,
        continuity_context=continuity_context,
        previous_issues=previous_issues,
    )
    started = time.perf_counter()
    recheck_model = llm_gateway.resolve_model_name("review")
    try:
        budget_service.ensure_budget(session, project.id, chapter.id)
        response_content, usage = await llm_gateway.chat(
            messages,
            temperature=CONSENSUS_TEMPERATURE,
            max_tokens=12000,
            json_mode=True,
            role="review",
            escalate=False,
        )
    except budget_service.BudgetExceededError as exc:
        meta["outcome"] = "skipped_budget"
        meta["note"] = f"二次复判因 token 预算不足跳过：{exc}"
        return normalized, model_name, meta
    except Exception as exc:  # noqa: BLE001 - 复判失败不影响首次审稿结论
        trace_service.record_model_trace(
            project_id=project.id,
            chapter_id=chapter.id,
            agent_name=ReviewAgent.name,
            prompt_version=ReviewAgent.prompt_version,
            model_name=recheck_model,
            messages=messages,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="failed",
            error_message=f"consensus_recheck: {exc}",
        )
        meta["model_name"] = recheck_model
        meta["note"] = f"二次复判调用失败（{exc}），保留首次审稿结论。"
        return normalized, model_name, meta

    resolved_model = usage.get("_model") or recheck_model
    meta["model_name"] = resolved_model
    review_config = review_config_service.get_review_config(project)
    try:
        parsed = OutlineAgent.parse_json(response_content)
        second = review_service.normalize_review(
            parsed,
            ignored_categories=review_config["ignored_categories"],
            severity_overrides=review_config["severity_overrides"],
        )
        second = review_service.reconcile_length_issues(
            second,
            draft_text,
            resolve_word_bounds(blueprint, chapter, project),
        )
        second = review_service.merge_precheck_issues(second, precheck_issues)
    except (OutlineParseError, ValueError) as exc:
        trace_service.record_model_trace(
            project_id=project.id,
            chapter_id=chapter.id,
            agent_name=ReviewAgent.name,
            prompt_version=ReviewAgent.prompt_version,
            model_name=resolved_model,
            messages=messages,
            response_content=response_content,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="parse_error",
            error_message=f"consensus_recheck: {exc}",
        )
        meta["note"] = f"二次复判结果解析失败（{exc}），保留首次审稿结论。"
        return normalized, model_name, meta

    trace_service.record_model_trace(
        project_id=project.id,
        chapter_id=chapter.id,
        agent_name=ReviewAgent.name,
        prompt_version=ReviewAgent.prompt_version,
        model_name=resolved_model,
        messages=messages,
        response_content=response_content,
        usage=usage,
        latency_ms=int((time.perf_counter() - started) * 1000),
        status="success",
    )

    second_score = int(second.get("score") or 0)
    second_blocking = review_service.count_blocking_issues(second.get("issues"))
    meta["recheck_score"] = second_score
    meta["recheck_blocking_count"] = second_blocking
    if (
        second.get("passed")
        and second_blocking == 0
        and second_score >= CONSENSUS_PASS_MIN_SCORE
    ):
        meta["outcome"] = "overturned_pass"
        meta["note"] = (
            f"二次复判推翻首次未通过结论：首次 {first_score} 分（{first_blocking} 个阻断/重要问题），"
            f"复核 {second_score} 分通过，已采纳复核结果。"
        )
        return second, resolved_model, meta

    meta["outcome"] = "confirmed_fail"
    if second_blocking == 0:
        meta["note"] = (
            f"二次复判未达通过线：首次 {first_score} 分（{first_blocking} 个阻断/重要问题），"
            f"复核 {second_score} 分（低于 {CONSENSUS_PASS_MIN_SCORE} 分通过线），保留首次审稿结论。"
        )
    else:
        meta["note"] = (
            f"二次复判维持未通过：首次 {first_score} 分（{first_blocking} 个阻断/重要问题），"
            f"复核 {second_score} 分（{second_blocking} 个阻断/重要问题），保留首次审稿结论。"
        )
    return normalized, model_name, meta