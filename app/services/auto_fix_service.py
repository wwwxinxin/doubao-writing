from __future__ import annotations

import time
from collections.abc import AsyncIterator
from typing import Any

from sqlmodel import Session

from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.agents.review_agent import FIX_PROMPT_VERSION, ReviewAgent
from app.database import engine
from app.llm.gateway import llm_gateway
from app.models import Chapter, Project
from app.services import (
    draft_service,
    fact_service,
    generation_control,
    generation_settings_service,
    precheck_service,
    review_config_service,
    review_service,
)
from app.services.trace_service import record_model_trace


class AutoFixLoopError(RuntimeError):
    """自动审稿修复循环中的可展示错误。"""


async def _run_review(
    session: Session,
    *,
    chapter_id: str,
    project_id: str,
    blueprint: dict[str, Any],
    l1_markdown: str,
    l2_markdown: str,
    continuity_context: str,
) -> tuple[Any, dict[str, Any]]:
    chapter = session.get(Chapter, chapter_id)
    project = session.get(Project, project_id)
    if chapter is None or project is None:
        raise AutoFixLoopError("章节或项目不存在")

    draft_version = review_service.get_latest_content_version(session, chapter_id)
    draft_text = (draft_version.content_md or "").strip() if draft_version else ""
    if not draft_text:
        raise AutoFixLoopError("当前章节没有可审阅的正文")

    messages = ReviewAgent.build_review_messages(
        project=project,
        chapter=chapter,
        draft=draft_text,
        blueprint=blueprint,
        l1_markdown=l1_markdown,
        l2_markdown=l2_markdown,
        continuity_context=continuity_context,
    )

    started = time.perf_counter()
    try:
        response_content, usage = await llm_gateway.chat(
            messages,
            temperature=0.25,
            # 与手动审稿保持一致：给推理型模型预留充足推理额度。
            max_tokens=12000,
            json_mode=True,
        )
    except Exception as exc:  # noqa: BLE001 - 需要写入 Trace 后转成 SSE 错误
        record_model_trace(
            project_id=project_id,
            chapter_id=chapter_id,
            agent_name=ReviewAgent.name,
            prompt_version=ReviewAgent.prompt_version,
            messages=messages,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="failed",
            error_message=str(exc),
        )
        raise AutoFixLoopError(f"审稿模型调用失败：{exc}") from exc

    review_config = review_config_service.get_review_config(project)
    try:
        parsed = OutlineAgent.parse_json(response_content)
        normalized = review_service.normalize_review(
            parsed,
            ignored_categories=review_config["ignored_categories"],
            severity_overrides=review_config["severity_overrides"],
        )
        precheck_result = precheck_service.run_prechecks(
            session,
            project,
            chapter,
            draft_text,
            blueprint,
        )
        normalized = review_service.merge_precheck_issues(
            normalized, precheck_result["issues"]
        )
    except (OutlineParseError, ValueError) as exc:
        record_model_trace(
            project_id=project_id,
            chapter_id=chapter_id,
            agent_name=ReviewAgent.name,
            prompt_version=ReviewAgent.prompt_version,
            messages=messages,
            response_content=response_content,
            latency_ms=int((time.perf_counter() - started) * 1000),
            status="parse_error",
            error_message=str(exc),
        )
        raise AutoFixLoopError(f"审稿结果解析失败：{exc}") from exc

    review = review_service.create_review(
        session,
        chapter=chapter,
        draft_version=draft_version,
        normalized=normalized,
        model_name=llm_gateway.model,
    )

    record_model_trace(
        project_id=project_id,
        chapter_id=chapter_id,
        agent_name=ReviewAgent.name,
        prompt_version=ReviewAgent.prompt_version,
        messages=messages,
        response_content=response_content,
        usage=usage,
        latency_ms=int((time.perf_counter() - started) * 1000),
        status="success",
    )

    return review, review_service.review_to_dict(review)


async def run_auto_fix_loop(
    *,
    chapter_id: str,
    project_id: str,
    blueprint: dict[str, Any],
    blueprint_version_id: str | None,
    l1_markdown: str,
    l2_markdown: str,
    max_fix_rounds: int = 2,
    fix_scope: str = "blocker_major",
    cancel_token: generation_control.CancelToken | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """运行“审稿 → 流式修复 → 复审”循环。

    事件以 ``(event_name, data)`` 形式返回，由路由层编码为 SSE。
    每轮修复都会保存独立的 ``ai_fixed`` 版本，并关联当轮审稿记录。
    """
    max_fix_rounds = max(1, min(5, int(max_fix_rounds)))
    if fix_scope not in review_service.FIX_SCOPE_LEVELS:
        fix_scope = "blocker_major"
    fix_count = 0
    persistent_counts: dict[str, int] = {}
    stalled_fingerprints: list[str] = []

    yield "start", {
        "chapter_id": chapter_id,
        "max_fix_rounds": max_fix_rounds,
        "fix_scope": fix_scope,
    }

    try:
        with Session(engine) as session:
            initial_chapter = session.get(Chapter, chapter_id)
            continuity_context = await fact_service.build_continuity_context_async(
                session, project_id, initial_chapter
            )
            fix_continuity_context = await fact_service.build_continuity_context_async(
                session, project_id, initial_chapter, purpose="polish"
            )

            for fix_round in range(max_fix_rounds + 1):
                if cancel_token is not None:
                    cancel_token.raise_if_cancelled()

                yield "review_start", {
                    "chapter_id": chapter_id,
                    "fix_count": fix_count,
                }

                review, review_data = await _run_review(
                    session,
                    chapter_id=chapter_id,
                    project_id=project_id,
                    blueprint=blueprint,
                    l1_markdown=l1_markdown,
                    l2_markdown=l2_markdown,
                    continuity_context=continuity_context,
                )
                yield "review", review_data
                if cancel_token is not None:
                    cancel_token.raise_if_cancelled()

                actionable_issues, skipped_issue_count = (
                    review_service.select_actionable_issues(review_data, fix_scope)
                )
                actionable_review_data = review_service.build_fix_review_view(
                    {
                        **review_data,
                        "issues": actionable_issues,
                    },
                    generation_settings_service.get_repair_view_chars(),
                )
                latest_version = review_service.get_latest_content_version(
                    session, chapter_id
                )
                version_payload = {
                    "version_id": latest_version.id if latest_version else None,
                    "version_no": latest_version.version_no if latest_version else None,
                }
                unresolved_issues = review_service.build_unresolved_issue_view(
                    review_data.get("issues") or []
                )
                unresolved_blocking_count = review_service.count_blocking_issues(
                    review_data.get("issues") or []
                )
                current_blocking_fps = {
                    review_service.issue_fingerprint(issue)
                    for issue in (review_data.get("issues") or [])
                    if isinstance(issue, dict)
                    and issue.get("severity") in {"blocker", "major"}
                }
                persistent_counts = {
                    fp: persistent_counts.get(fp, 0) + 1
                    for fp in current_blocking_fps
                }
                stalled_fingerprints = sorted(
                    fp for fp, count in persistent_counts.items() if count >= 3
                )
                convergence_payload = {
                    "unresolved_issues": unresolved_issues,
                    "unresolved_issue_count": len(review_data.get("issues") or []),
                    "unresolved_blocking_count": unresolved_blocking_count,
                    "needs_attention": unresolved_blocking_count > 0,
                    "persistent_issue_count": len(stalled_fingerprints),
                    "stalled": bool(stalled_fingerprints),
                }

                if review.passed or not review_data["issues"]:
                    yield "done", {
                        "reason": "passed" if review.passed else "no_actionable_issues",
                        "review": review_data,
                        "round_no": review.round_no,
                        "fix_count": fix_count,
                        "actionable_issue_count": len(actionable_issues),
                        "skipped_issue_count": skipped_issue_count,
                        "unresolved_issues": [],
                        "unresolved_issue_count": 0,
                        "unresolved_blocking_count": 0,
                        "needs_attention": False,
                        "persistent_issue_count": 0,
                        "stalled": False,
                        **version_payload,
                    }
                    return

                if not actionable_issues:
                    yield "fix_skipped", {
                        "chapter_id": chapter_id,
                        "review_id": review.id,
                        "round_no": review.round_no,
                        "fix_scope": fix_scope,
                        "skipped_issue_count": skipped_issue_count,
                        "message": "当前问题级别不在自动修复范围内，已保留给人工处理。",
                    }
                    yield "done", {
                        "reason": "fix_policy_skip",
                        "review": review_data,
                        "round_no": review.round_no,
                        "fix_count": fix_count,
                        "actionable_issue_count": 0,
                        "skipped_issue_count": skipped_issue_count,
                        **convergence_payload,
                        **version_payload,
                        "message": (
                            f"剩余 {len(review_data.get('issues') or [])} 个问题不在自动修复范围内"
                            f"（其中阻断/重要 {unresolved_blocking_count} 个），已保留给人工处理。"
                        ),
                    }
                    return

                if fix_round >= max_fix_rounds:
                    if stalled_fingerprints:
                        yield "convergence", {
                            "chapter_id": chapter_id,
                            "round_no": review.round_no,
                            "fix_round": fix_count,
                            "stalled": True,
                            "message": (
                                f"连续 {fix_count} 轮修复后仍有 {len(stalled_fingerprints)} 个问题反复出现，"
                                "已达到最大修复轮数，建议人工介入。"
                            ),
                            **convergence_payload,
                        }
                    yield "done", {
                        "reason": "max_fix_rounds_reached",
                        "review": review_data,
                        "round_no": review.round_no,
                        "fix_count": fix_count,
                        "actionable_issue_count": len(actionable_issues),
                        "skipped_issue_count": skipped_issue_count,
                        **convergence_payload,
                        **version_payload,
                        "message": (
                            f"已达到最大修复轮数 {max_fix_rounds}，仍有 "
                            f"{len(review_data.get('issues') or [])} 个问题待处理"
                            f"（其中阻断/重要 {unresolved_blocking_count} 个）。"
                        ),
                    }
                    return

                if fix_count >= 2 and stalled_fingerprints:
                    yield "convergence", {
                        "chapter_id": chapter_id,
                        "round_no": review.round_no,
                        "fix_round": fix_count,
                        "stalled": True,
                        "message": (
                            f"连续 2 轮修复后仍有 {len(stalled_fingerprints)} 个问题反复出现，"
                            "判定为修复收敛停滞，已提前停止以节省调用；剩余问题保留给人工处理。"
                        ),
                        **convergence_payload,
                    }
                    yield "done", {
                        "reason": "stalled_issue",
                        "review": review_data,
                        "round_no": review.round_no,
                        "fix_count": fix_count,
                        "actionable_issue_count": len(actionable_issues),
                        "skipped_issue_count": skipped_issue_count,
                        **convergence_payload,
                        **version_payload,
                        "message": (
                            f"自动修复收敛停滞：连续 2 轮修复后仍有 {len(stalled_fingerprints)} 个问题未解决，"
                            "已提前停止并保留给人工处理。"
                        ),
                    }
                    return

                chapter = session.get(Chapter, chapter_id)
                project = session.get(Project, project_id)
                draft_version = review_service.get_latest_content_version(
                    session, chapter_id
                )
                draft_text = (draft_version.content_md or "").strip() if draft_version else ""
                if chapter is None or project is None or not draft_text:
                    raise AutoFixLoopError("修复前正文不存在")

                messages = ReviewAgent.build_fix_messages(
                    project=project,
                    chapter=chapter,
                    draft=draft_text,
                    blueprint=blueprint,
                    review=actionable_review_data,
                    continuity_context=fix_continuity_context,
                )

                yield "fix_start", {
                    "chapter_id": chapter_id,
                    "review_id": review.id,
                    "round_no": review.round_no,
                    "fix_round": fix_count + 1,
                    "actionable_issue_count": len(actionable_issues),
                    "skipped_issue_count": skipped_issue_count,
                }

                if cancel_token is not None:
                    cancel_token.raise_if_cancelled()

                started = time.perf_counter()
                chunks: list[str] = []
                async for delta in llm_gateway.chat_stream(
                    messages,
                    temperature=0.7,
                    max_tokens=generation_settings_service.get_main_output_tokens(),
                ):
                    if cancel_token is not None:
                        cancel_token.raise_if_cancelled()
                    chunks.append(delta)
                    yield "delta", {"text": delta}

                if cancel_token is not None:
                    cancel_token.raise_if_cancelled()

                content = "".join(chunks).strip()
                if not content:
                    raise AutoFixLoopError("模型未返回有效修复稿")

                if content == draft_text.strip():
                    yield "convergence", {
                        "chapter_id": chapter_id,
                        "round_no": review.round_no,
                        "fix_round": fix_count + 1,
                        "stalled": True,
                        "message": "模型返回的修复稿与当前正文完全一致，未保存新版本，已停止自动修复。",
                        **convergence_payload,
                    }
                    yield "done", {
                        "reason": "no_content_change",
                        "review": review_data,
                        "round_no": review.round_no,
                        "fix_count": fix_count,
                        "actionable_issue_count": len(actionable_issues),
                        "skipped_issue_count": skipped_issue_count,
                        **convergence_payload,
                        **version_payload,
                        "message": (
                            "修复稿与当前正文完全一致，已跳过保存并停止自动修复；"
                            f"仍有 {len(review_data.get('issues') or [])} 个问题待人工确认。"
                        ),
                    }
                    return

                version = draft_service.save_ai_fix(
                    session,
                    chapter,
                    content,
                    model_name=llm_gateway.model,
                    review_id=review.id,
                    blueprint_version_id=blueprint_version_id,
                )
                review.fix_version_id = version.id
                session.add(review)
                session.commit()

                record_model_trace(
                    project_id=project_id,
                    chapter_id=chapter_id,
                    agent_name="fix_agent",
                    prompt_version=FIX_PROMPT_VERSION,
                    messages=messages,
                    response_content=content,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    status="success",
                )

                fix_count += 1
                yield "fix_saved", {
                    "review_id": review.id,
                    "round_no": review.round_no,
                    "fix_round": fix_count,
                    "version_id": version.id,
                    "version_no": version.version_no,
                    "word_count": chapter.word_count,
                }

            raise AutoFixLoopError("自动修复循环异常结束")

    except generation_control.GenerationCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - SSE 需要把错误发送给前端
        yield "error", {"message": str(exc)}
