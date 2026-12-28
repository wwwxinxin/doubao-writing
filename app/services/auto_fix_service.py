from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator
from typing import Any

from sqlmodel import Session

from app.agents.base import count_text_words, resolve_word_bounds
from app.agents.outline_agent import OutlineAgent, OutlineParseError
from app.agents.review_agent import (
    COMPRESS_PROMPT_VERSION,
    FIX_PROMPT_VERSION,
    TARGETED_FIX_PROMPT_VERSION,
    ReviewAgent,
)
from app.database import engine
from app.llm.gateway import llm_gateway
from app.models import Chapter, ChapterVersion, Project
from app.services import (
    budget_service,
    chapter_digest_service,
    draft_service,
    fact_service,
    generation_control,
    generation_settings_service,
    precheck_service,
    review_config_service,
    review_consensus_service,
    review_service,
)
from app.services.trace_service import record_model_trace




def _chunk_target_words(bounds: tuple[int, int]) -> int:
    """分块压缩的整章目标字数：比安全上限再低约 10%，吸收模型超出预算的偏差。"""
    low, high = bounds
    margin = max(20, int(round((high - low) * 0.15)))
    safe_high = max(low, high - margin)
    return max(low, int(round(safe_high * 0.9)))


def _split_compression_chunks(text: str, max_chunk_words: int = 500) -> list[str]:
    """按自然段/句子把正文切成约 500 字以内的片段，供分块限额压缩使用。"""
    units: list[str] = []
    for paragraph in (text or "").splitlines():
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if count_text_words(paragraph) <= max_chunk_words:
            units.append(paragraph)
            continue
        sentences = [part.strip() for part in re.split(r"(?<=[。！？!?…])", paragraph) if part.strip()]
        if not sentences:
            units.append(paragraph)
            continue
        buffer = ""
        for sentence in sentences:
            candidate = f"{buffer}{sentence}"
            if buffer and count_text_words(candidate) > max_chunk_words:
                units.append(buffer.strip())
                buffer = sentence
            else:
                buffer = candidate
        if buffer.strip():
            units.append(buffer.strip())

    chunks: list[str] = []
    current: list[str] = []
    current_words = 0
    for unit in units:
        unit_words = count_text_words(unit)
        if current and current_words + unit_words > max_chunk_words:
            chunks.append("\n".join(current))
            current = []
            current_words = 0
        current.append(unit)
        current_words += unit_words
    if current:
        if chunks and current_words < 120:
            chunks[-1] = chunks[-1] + "\n" + "\n".join(current)
        else:
            chunks.append("\n".join(current))
    return chunks


def _should_restore_best_attempt(
    best_attempt: dict[str, Any] | None,
    *,
    current_blocking: int,
    current_score: int,
    current_version_id: str | None,
    current_is_local_precheck: bool = False,
) -> bool:
    """最后一轮修复让问题变多或评分明显下降时，回退到此前较优版本。

    仅当更优尝试对应一个可恢复的历史版本时才回退；历史版本本身全部保留。
    本地预检短路审稿的 60 分是哨兵分，不能与模型评分直接比较；
    当前轮是本地预检时不做评分回退，最佳尝试是预检时只在阻断数严格更少时回退。
    """
    if not best_attempt or not best_attempt.get("version_id"):
        return False
    if best_attempt["version_id"] == current_version_id:
        return False
    if current_is_local_precheck:
        return False
    if best_attempt["blocking"] < current_blocking:
        return True
    if best_attempt.get("local_precheck"):
        return False
    return (
        best_attempt["blocking"] == current_blocking
        and best_attempt["score"] >= current_score + 5
    )


def _restore_best_attempt(
    session: Session,
    *,
    chapter_id: str,
    best_attempt: dict[str, Any],
    current_version_id: str | None,
) -> dict[str, Any] | None:
    chapter = session.get(Chapter, chapter_id)
    best_version = session.get(ChapterVersion, best_attempt["version_id"])
    if chapter is None or best_version is None:
        return None
    old_version = (
        session.get(ChapterVersion, current_version_id) if current_version_id else None
    )
    chapter.current_version_id = best_version.id
    chapter.word_count = count_text_words(best_version.content_md or "")
    session.add(chapter)
    session.commit()
    session.refresh(chapter)
    return {
        "reverted": True,
        "reverted_from_version_id": current_version_id,
        "reverted_from_version_no": old_version.version_no if old_version else None,
        "reverted_to_version_id": best_version.id,
        "reverted_to_version_no": best_version.version_no,
        "reverted_to_round_no": best_attempt["round_no"],
        "reverted_to_score": best_attempt["score"],
        "restored_word_count": chapter.word_count,
    }


def _extract_targeted_patches(parsed: Any) -> list[dict[str, str]]:
    """从模型 JSON 里提取局部补丁，过滤空补丁与明显不安全的超长替换。"""
    raw_patches: Any = None
    if isinstance(parsed, dict):
        raw_patches = parsed.get("patches")
        if raw_patches is None:
            raw_patches = parsed.get("edits") or parsed.get("replacements")
    if not isinstance(raw_patches, list):
        return []
    patches: list[dict[str, str]] = []
    for item in raw_patches:
        if not isinstance(item, dict):
            continue
        find = item.get("find")
        replace = item.get("replace")
        if not isinstance(find, str) or not isinstance(replace, str):
            continue
        find = find.strip("\n")
        replace = replace.strip("\n")
        if len(find.strip()) < 6:
            continue
        if find == replace:
            continue
        # 定向补丁应当只改局部片段；若一次性给出上千字的“补丁”，交给整章修复兜底更安全。
        if len(replace) > 1400 or len(find) > 1600:
            continue
        patches.append(
            {
                "issue": str(item.get("issue") or item.get("reason") or "").strip(),
                "find": find,
                "replace": replace,
            }
        )
        if len(patches) >= 12:
            break
    return patches


def _apply_targeted_patches(
    draft_text: str, patches: list[dict[str, str]]
) -> tuple[str | None, list[dict[str, Any]], list[str]]:
    """精确应用局部补丁：find 必须在当前正文中唯一命中，未命中的补丁跳过并记录原因。"""
    if not draft_text or not patches:
        return None, [], ["没有可应用的补丁"]
    original_words = count_text_words(draft_text)
    content = draft_text
    applied: list[dict[str, Any]] = []
    skipped: list[str] = []
    for index, patch in enumerate(patches, start=1):
        find = patch["find"]
        replace = patch["replace"]
        occurrences = content.count(find)
        if occurrences != 1:
            skipped.append(
                f"补丁 {index} 命中 {occurrences} 次，要求唯一命中"
            )
            continue
        start = content.find(find)
        content = content[:start] + replace + content[start + len(find) :]
        applied.append(
            {
                "index": index,
                "issue": patch.get("issue") or "",
                "find_chars": len(find),
                "replace_chars": len(replace),
            }
        )
    if not applied:
        return None, [], skipped or ["没有可应用的补丁"]
    new_words = count_text_words(content)
    if new_words < max(120, int(original_words * 0.45)):
        return None, [], [f"补丁使正文从 {original_words} 字骤减到 {new_words} 字，判定不安全"]
    if content.strip() == draft_text.strip():
        return None, [], ["补丁应用后正文没有变化"]
    return content, applied, skipped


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
    previous_issues: list[dict[str, Any]] | None = None,
) -> tuple[Any, dict[str, Any]]:
    chapter = session.get(Chapter, chapter_id)
    project = session.get(Project, project_id)
    if chapter is None or project is None:
        raise AutoFixLoopError("章节或项目不存在")

    draft_version = review_service.get_current_content_version(session, chapter)
    draft_text = (draft_version.content_md or "").strip() if draft_version else ""
    if not draft_text:
        raise AutoFixLoopError("当前章节没有可审阅的正文")

    # P1 分层审稿：先跑本地确定性预检；发现 blocker/major 时可直接短路，省掉本轮模型审稿。
    precheck_result = precheck_service.run_prechecks(
        session, project, chapter, draft_text, blueprint
    )
    precheck_config = generation_settings_service.get_precheck_config()
    precheck_issues = list(precheck_result.get("issues") or [])
    precheck_blocking = [
        issue for issue in precheck_issues
        if isinstance(issue, dict) and issue.get("severity") in {"blocker", "major"}
    ]
    if precheck_blocking and precheck_config.get("short_circuit_on_major", True):
        normalized = {
            "score": 60,
            "passed": False,
            "summary": (
                f"本地确定性预检发现 {len(precheck_blocking)} 项阻断/重要问题，"
                "本轮跳过模型审稿，先修复后再复审。"
            ),
            "issues": precheck_issues,
            "previous_issue_checks": [],
        }
        review = review_service.create_review(
            session,
            chapter=chapter,
            draft_version=draft_version,
            normalized=normalized,
            model_name="local_precheck",
        )
        review_data = review_service.review_to_dict(review)
        review_data["precheck_stats"] = precheck_result.get("stats") or {}
        review_data["skipped_model_review"] = True
        return review, review_data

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

    # 模型路由：常规审稿走强模型；仅当调用或解析失败时升级到升级模型重试一次。
    review_model = llm_gateway.resolve_model_name("review")
    escalation_model = llm_gateway.resolve_model_name("review", escalate=True)
    attempt_plan = [False]
    if escalation_model and escalation_model != review_model:
        attempt_plan.append(True)
    response_content = ""
    usage: dict[str, Any] = {}
    normalized: dict[str, Any] | None = None
    last_error: Exception | None = None
    last_kind = "failed"
    for attempt_index, escalate in enumerate(attempt_plan):
        resolved_model = llm_gateway.resolve_model_name("review", escalate=escalate)
        started = time.perf_counter()
        try:
            budget_service.ensure_budget(session, project_id, chapter_id)
            response_content, usage = await llm_gateway.chat(
                messages,
                temperature=0.25,
                # 与手动审稿保持一致：给推理型模型预留充足推理额度。
                max_tokens=12000,
                json_mode=True,
                role="review",
                escalate=escalate,
            )
        except budget_service.BudgetExceededError as exc:
            raise AutoFixLoopError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - 需要写入 Trace 后转成 SSE 错误
            record_model_trace(
                project_id=project_id,
                chapter_id=chapter_id,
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
            raise AutoFixLoopError(f"审稿模型调用失败：{exc}") from exc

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
                resolve_word_bounds(blueprint, chapter, project),
            )
            normalized = review_service.merge_precheck_issues(
                normalized, precheck_issues
            )
        except (OutlineParseError, ValueError) as exc:
            record_model_trace(
                project_id=project_id,
                chapter_id=chapter_id,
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
            raise AutoFixLoopError(f"审稿结果解析失败：{exc}") from exc
        break

    if normalized is None:
        raise AutoFixLoopError(
            f"审稿结果解析失败：{last_error}" if last_kind == "parse_error" else f"审稿模型调用失败：{last_error}"
        )

    first_latency_ms = int((time.perf_counter() - started) * 1000)
    first_model = usage.get("_model") or llm_gateway.resolve_model_name("review")
    normalized, final_model, consensus_meta = await review_consensus_service.maybe_recheck_near_pass(
        session,
        project=project,
        chapter=chapter,
        draft_text=draft_text,
        blueprint=blueprint,
        l1_markdown=l1_markdown,
        l2_markdown=l2_markdown,
        continuity_context=continuity_context,
        previous_issues=previous_issues,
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
        project_id=project_id,
        chapter_id=chapter_id,
        agent_name=ReviewAgent.name,
        prompt_version=ReviewAgent.prompt_version,
        model_name=first_model,
        messages=messages,
        response_content=response_content,
        usage=usage,
        latency_ms=first_latency_ms,
        status="success",
    )

    review_data = review_service.review_to_dict(review)
    review_data["precheck_stats"] = precheck_result.get("stats") or {}
    review_data["skipped_model_review"] = False
    if consensus_meta is not None:
        review_data["consensus_recheck"] = consensus_meta
    review_data["previous_issue_checks"] = normalized.get("previous_issue_checks") or []
    return review, review_data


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
    best_attempt: dict[str, Any] | None = None
    previous_blocking_issues: list[dict[str, Any]] = []
    last_issue_closure: dict[str, Any] | None = None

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
                chapter = session.get(Chapter, chapter_id)
                if chapter is None:
                    raise AutoFixLoopError("章节不存在")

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
                    previous_issues=previous_blocking_issues if fix_count > 0 and previous_blocking_issues else None,
                )
                if fix_count > 0 and previous_blocking_issues:
                    issue_closure = review_service.build_issue_closure(
                        previous_blocking_issues,
                        review_data.get("issues") or [],
                        review_data.get("previous_issue_checks") or [],
                    )
                    review_data["issue_closure"] = issue_closure
                    last_issue_closure = issue_closure
                    yield "fix_recheck", {
                        "chapter_id": chapter_id,
                        "round_no": review.round_no,
                        "fix_count": fix_count,
                        "issue_closure": issue_closure,
                        "message": (
                            f"修复后逐项复核：上一轮 {issue_closure['previous_count']} 个阻断/重要问题中，"
                            f"已解决 {issue_closure['resolved_count']} 个，仍存在 {issue_closure['persists_count']} 个，"
                            f"待确认 {issue_closure['uncertain_count']} 个，新增 {issue_closure['new_blocking_count']} 个。"
                        ),
                    }
                yield "review", review_data
                if cancel_token is not None:
                    cancel_token.raise_if_cancelled()
                previous_blocking_issues = review_service.blocking_issue_view(
                    review_data.get("issues") or []
                )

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
                latest_version = review_service.get_current_content_version(
                    session, chapter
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
                try:
                    attempt_score = int(review_data.get("score") or 0)
                except (TypeError, ValueError):
                    attempt_score = 0
                is_local_precheck = bool(review_data.get("skipped_model_review"))
                attempt_summary = {
                    "review": review,
                    "review_data": review_data,
                    "blocking": unresolved_blocking_count,
                    "score": attempt_score,
                    "version_id": review.draft_version_id,
                    "round_no": review.round_no,
                    "local_precheck": is_local_precheck,
                }
                if best_attempt is None:
                    best_attempt = attempt_summary
                elif attempt_summary["blocking"] < best_attempt["blocking"]:
                    best_attempt = attempt_summary
                elif attempt_summary["blocking"] == best_attempt["blocking"]:
                    if not is_local_precheck and (
                        best_attempt.get("local_precheck")
                        or attempt_summary["score"] > best_attempt["score"]
                    ):
                        best_attempt = attempt_summary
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
                    auto_digest: dict[str, Any] | None = None
                    if review.passed:
                        yield "digest_start", {
                            "chapter_id": chapter_id,
                            "round_no": review.round_no,
                            "message": "章节审稿已通过，正在自动沉淀前情回顾与候选事实…",
                        }
                        try:
                            auto_digest = await chapter_digest_service.digest_passed_chapter(
                                session, chapter, reason="auto_fix_passed"
                            )
                        except Exception as exc:  # noqa: BLE001 - 自动沉淀失败不影响通过
                            auto_digest = {
                                "chapter_id": chapter_id,
                                "ok": False,
                                "errors": [str(exc)],
                            }
                        yield "digest_done", {
                            "chapter_id": chapter_id,
                            "auto_digest": auto_digest,
                            "message": "前情回顾与候选事实已自动沉淀。"
                            if auto_digest.get("ok")
                            else "自动沉淀前情部分失败，不影响本章通过；可在章节详情中手动补生成。",
                        }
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
                        **({"auto_digest": auto_digest} if auto_digest is not None else {}),
                        **({"issue_closure": last_issue_closure} if last_issue_closure else {}),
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
                        **({"issue_closure": last_issue_closure} if last_issue_closure else {}),
                        "message": (
                            f"剩余 {len(review_data.get('issues') or [])} 个问题不在自动修复范围内"
                            f"（其中阻断/重要 {unresolved_blocking_count} 个），已保留给人工处理。"
                        ),
                    }
                    return

                if fix_round >= max_fix_rounds:
                    rollback_payload: dict[str, Any] = {"reverted": False}
                    done_review_data = review_data
                    done_convergence = convergence_payload
                    done_version_payload = version_payload
                    done_blocking_count = unresolved_blocking_count
                    rollback_note = ""
                    if _should_restore_best_attempt(
                        best_attempt,
                        current_blocking=unresolved_blocking_count,
                        current_score=attempt_score,
                        current_version_id=version_payload.get("version_id"),
                        current_is_local_precheck=is_local_precheck,
                    ):
                        restored = _restore_best_attempt(
                            session,
                            chapter_id=chapter_id,
                            best_attempt=best_attempt,
                            current_version_id=version_payload.get("version_id"),
                        )
                        if restored:
                            rollback_payload = restored
                            done_review_data = best_attempt["review_data"]
                            done_blocking_count = best_attempt["blocking"]
                            restored_issues = done_review_data.get("issues") or []
                            done_convergence = {
                                "unresolved_issues": review_service.build_unresolved_issue_view(
                                    restored_issues
                                ),
                                "unresolved_issue_count": len(restored_issues),
                                "unresolved_blocking_count": done_blocking_count,
                                "needs_attention": done_blocking_count > 0,
                                "persistent_issue_count": len(stalled_fingerprints),
                                "stalled": bool(stalled_fingerprints),
                            }
                            done_version_payload = {
                                "version_id": restored["reverted_to_version_id"],
                                "version_no": restored["reverted_to_version_no"],
                            }
                            rollback_note = (
                                f"检测到最后一轮修复使问题增多或评分明显下降，"
                                f"已自动回退到第 {restored['reverted_to_round_no']} 轮审稿对应的第 "
                                f"{restored['reverted_to_version_no']} 版（较差修复稿仍保留在历史版本中）。"
                            )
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
                            **done_convergence,
                        }
                    yield "done", {
                        "reason": "max_fix_rounds_reached",
                        "review": done_review_data,
                        "round_no": review.round_no,
                        "fix_count": fix_count,
                        "actionable_issue_count": len(actionable_issues),
                        "skipped_issue_count": skipped_issue_count,
                        **done_convergence,
                        **done_version_payload,
                        **rollback_payload,
                        **({"issue_closure": last_issue_closure} if last_issue_closure else {}),
                        "message": (
                            f"已达到最大修复轮数 {max_fix_rounds}，仍有 "
                            f"{len(done_review_data.get('issues') or [])} 个问题待处理"
                            f"（其中阻断/重要 {done_blocking_count} 个）。"
                            + (f" {rollback_note}" if rollback_note else "")
                        ),
                    }
                    return

                if fix_count >= 2 and stalled_fingerprints:
                    rollback_payload = {"reverted": False}
                    done_review_data = review_data
                    done_convergence = convergence_payload
                    done_version_payload = version_payload
                    done_blocking_count = unresolved_blocking_count
                    rollback_note = ""
                    if _should_restore_best_attempt(
                        best_attempt,
                        current_blocking=unresolved_blocking_count,
                        current_score=attempt_score,
                        current_version_id=version_payload.get("version_id"),
                        current_is_local_precheck=is_local_precheck,
                    ):
                        restored = _restore_best_attempt(
                            session,
                            chapter_id=chapter_id,
                            best_attempt=best_attempt,
                            current_version_id=version_payload.get("version_id"),
                        )
                        if restored:
                            rollback_payload = restored
                            done_review_data = best_attempt["review_data"]
                            done_blocking_count = best_attempt["blocking"]
                            restored_issues = done_review_data.get("issues") or []
                            done_convergence = {
                                "unresolved_issues": review_service.build_unresolved_issue_view(
                                    restored_issues
                                ),
                                "unresolved_issue_count": len(restored_issues),
                                "unresolved_blocking_count": done_blocking_count,
                                "needs_attention": done_blocking_count > 0,
                                "persistent_issue_count": len(stalled_fingerprints),
                                "stalled": bool(stalled_fingerprints),
                            }
                            done_version_payload = {
                                "version_id": restored["reverted_to_version_id"],
                                "version_no": restored["reverted_to_version_no"],
                            }
                            rollback_note = (
                                f"检测到最后一轮修复使问题增多或评分明显下降，"
                                f"已自动回退到第 {restored['reverted_to_round_no']} 轮审稿对应的第 "
                                f"{restored['reverted_to_version_no']} 版（较差修复稿仍保留在历史版本中）。"
                            )
                    yield "convergence", {
                        "chapter_id": chapter_id,
                        "round_no": review.round_no,
                        "fix_round": fix_count,
                        "stalled": True,
                        "message": (
                            f"连续 2 轮修复后仍有 {len(stalled_fingerprints)} 个问题反复出现，"
                            "判定为修复收敛停滞，已提前停止以节省调用；剩余问题保留给人工处理。"
                        ),
                        **done_convergence,
                    }
                    yield "done", {
                        "reason": "stalled_issue",
                        "review": done_review_data,
                        "round_no": review.round_no,
                        "fix_count": fix_count,
                        "actionable_issue_count": len(actionable_issues),
                        "skipped_issue_count": skipped_issue_count,
                        **done_convergence,
                        **done_version_payload,
                        **rollback_payload,
                        **({"issue_closure": last_issue_closure} if last_issue_closure else {}),
                        "message": (
                            f"自动修复收敛停滞：连续 2 轮修复后仍有 {len(stalled_fingerprints)} 个问题未解决，"
                            "已提前停止并保留给人工处理。"
                            + (f" {rollback_note}" if rollback_note else "")
                        ),
                    }
                    return

                chapter = session.get(Chapter, chapter_id)
                project = session.get(Project, project_id)
                draft_version = review_service.get_current_content_version(
                    session, chapter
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
                targeted_messages = ReviewAgent.build_targeted_fix_messages(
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
                    "fix_mode": "targeted_then_full",
                }

                if cancel_token is not None:
                    cancel_token.raise_if_cancelled()

                started = time.perf_counter()
                content = ""
                used_targeted = False
                used_messages = messages
                used_prompt_version = FIX_PROMPT_VERSION
                used_fix_model = llm_gateway.resolve_model_name("fix")
                applied_patch_count = 0
                fallback_reason = ""

                # 第一优先级：局部定向修复。只做小范围精确替换，其余原文逐字保留，
                # 避免整章重写把原本没问题的段落改坏（v0.2.5 的版本回退作为最后保险）。
                targeted_started = time.perf_counter()
                targeted_response = ""
                targeted_usage: dict[str, Any] | None = None
                targeted_error: str | None = None
                try:
                    budget_service.ensure_budget(session, project_id, chapter_id)
                    targeted_response, targeted_usage = await llm_gateway.chat(
                        targeted_messages,
                        temperature=0.35,
                        max_tokens=min(
                            8000, generation_settings_service.get_main_output_tokens()
                        ),
                        json_mode=True,
                        role="fix",
                    )
                except budget_service.BudgetExceededError:
                    raise
                except generation_control.GenerationCancelled:
                    raise
                except Exception as exc:  # noqa: BLE001 - 定向修复失败时回退整章修复
                    targeted_error = str(exc)
                targeted_latency_ms = int((time.perf_counter() - targeted_started) * 1000)

                if targeted_error is None:
                    try:
                        parsed_patches = OutlineAgent.parse_json(targeted_response)
                        patches = _extract_targeted_patches(parsed_patches)
                        patched_content, applied_patches, skipped_patches = (
                            _apply_targeted_patches(draft_text, patches)
                        )
                    except (OutlineParseError, ValueError, TypeError) as exc:
                        patched_content, applied_patches, skipped_patches = (
                            None,
                            [],
                            [f"补丁 JSON 解析失败：{exc}"],
                        )
                    trace_status = "success" if patched_content else "parse_error"
                    record_model_trace(
                        project_id=project_id,
                        chapter_id=chapter_id,
                        agent_name="fix_agent",
                        prompt_version=TARGETED_FIX_PROMPT_VERSION,
                        model_name=(targeted_usage or {}).get("_model"),
                        messages=targeted_messages,
                        response_content=targeted_response or "",
                        usage=targeted_usage or {},
                        latency_ms=targeted_latency_ms,
                        status=trace_status,
                        error_message=None if patched_content else "；".join(skipped_patches),
                    )
                    if patched_content:
                        content = patched_content
                        used_targeted = True
                        used_messages = targeted_messages
                        used_prompt_version = TARGETED_FIX_PROMPT_VERSION
                        used_fix_model = (targeted_usage or {}).get("_model") or used_fix_model
                        applied_patch_count = len(applied_patches)
                    else:
                        fallback_reason = "；".join(skipped_patches) or "没有可安全应用的局部补丁"
                else:
                    fallback_reason = f"局部修复调用失败：{targeted_error}"
                    record_model_trace(
                        project_id=project_id,
                        chapter_id=chapter_id,
                        agent_name="fix_agent",
                        prompt_version=TARGETED_FIX_PROMPT_VERSION,
                        model_name=llm_gateway.resolve_model_name("fix"),
                        messages=targeted_messages,
                        latency_ms=targeted_latency_ms,
                        status="failed",
                        error_message=targeted_error,
                    )

                if used_targeted:
                    if cancel_token is not None:
                        cancel_token.raise_if_cancelled()
                    yield "fix_targeted_applied", {
                        "chapter_id": chapter_id,
                        "review_id": review.id,
                        "round_no": review.round_no,
                        "fix_round": fix_count + 1,
                        "fix_mode": "targeted",
                        "patches_applied": applied_patch_count,
                        "message": f"已局部定向修复 {applied_patch_count} 处，未涉及段落保持原文。",
                    }
                    # 前端沿用 delta 流式缓冲展示修复结果；局部补丁已在服务端应用完成，
                    # 这里按块发送最终文本，让用户看到完整修复稿而不必再等整章模型输出。
                    for index in range(0, len(content), 360):
                        yield "delta", {"text": content[index : index + 360]}
                else:
                    yield "fix_fallback", {
                        "chapter_id": chapter_id,
                        "review_id": review.id,
                        "round_no": review.round_no,
                        "fix_round": fix_count + 1,
                        "fix_mode": "full_rewrite",
                        "reason": fallback_reason[:300],
                        "message": "局部定向修复不可用，回退为整章修复。",
                    }
                    used_messages = messages
                    used_prompt_version = FIX_PROMPT_VERSION
                    try:
                        budget_service.ensure_budget(session, project_id, chapter_id)
                    except budget_service.BudgetExceededError as exc:
                        raise AutoFixLoopError(str(exc)) from exc
                    full_started = time.perf_counter()
                    chunks: list[str] = []
                    async for delta in llm_gateway.chat_stream(
                        messages,
                        temperature=0.7,
                        max_tokens=generation_settings_service.get_main_output_tokens(),
                        role="fix",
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
                    started = full_started
                    used_fix_model = llm_gateway.resolve_model_name("fix")

                if cancel_token is not None:
                    cancel_token.raise_if_cancelled()

                content = content.strip()
                if not content:
                    raise AutoFixLoopError("模型未返回有效修复稿")
                generated_content = content

                # 篇幅兜底：模型修复时可能继续扩写或只压缩不足，若修复稿仍超蓝图上限，
                # 追加一次独立的“只做删减”压缩调用，避免自动修复反而变长。
                compress_bounds = resolve_word_bounds(blueprint, chapter, project)
                content_words = count_text_words(content)
                if compress_bounds and content_words > compress_bounds[1]:
                    max_words = compress_bounds[1]
                    before_words = content_words
                    compress_messages = ReviewAgent.build_compress_messages(
                        project=project,
                        chapter=chapter,
                        draft=content,
                        blueprint=blueprint,
                    )
                    yield "length_compress_start", {
                        "chapter_id": chapter_id,
                        "review_id": review.id,
                        "round_no": review.round_no,
                        "fix_round": fix_count + 1,
                        "current_words": before_words,
                        "target_max_words": max_words,
                        "overflow_words": before_words - max_words,
                        "message": (
                            f"修复稿约 {before_words} 字，仍超目标上限 {max_words} 字，"
                            "正在自动压缩篇幅…"
                        ),
                    }
                    compress_attempts = 0
                    accepted_any = False
                    compress_aborted = False
                    last_compress_error: str | None = None
                    for compress_attempt in range(1, 4):
                        if content_words <= max_words:
                            break
                        compress_attempts = compress_attempt
                        retry_hint = None
                        if compress_attempt > 1:
                            retry_hint = (
                                f"上一轮压缩稿仍有约 {content_words} 字，尚未降到上限 {max_words} 字以内。"
                                "这一次必须大幅删减：优先删除环境铺陈、重复解释、次要动作描写和过渡句，"
                                f"直接压到 {max_words} 字以内（建议更短一些），不要再保留所有细节。"
                            )
                        attempt_messages = ReviewAgent.build_compress_messages(
                            project=project,
                            chapter=chapter,
                            draft=content,
                            blueprint=blueprint,
                            retry_hint=retry_hint,
                        )
                        attempt_started = time.perf_counter()
                        compressed_content: str | None = None
                        compress_error: str | None = None
                        compress_usage: dict[str, Any] | None = None
                        try:
                            compressed_content, compress_usage = await llm_gateway.chat(
                                attempt_messages,
                                temperature=0.2,
                                max_tokens=generation_settings_service.get_main_output_tokens(),
                                role="compress",
                            )
                        except generation_control.GenerationCancelled:
                            raise
                        except Exception as exc:  # noqa: BLE001 - 压缩失败不影响原修复稿保存
                            compress_error = str(exc)
                        attempt_latency_ms = int((time.perf_counter() - attempt_started) * 1000)
                        if compress_error is not None:
                            last_compress_error = compress_error
                            compress_aborted = True
                            record_model_trace(
                                project_id=project_id,
                                chapter_id=chapter_id,
                                agent_name="fix_agent",
                                prompt_version=COMPRESS_PROMPT_VERSION,
                                messages=attempt_messages,
                                latency_ms=attempt_latency_ms,
                                status="failed",
                                error_message=compress_error,
                            )
                            break
                        record_model_trace(
                            project_id=project_id,
                            chapter_id=chapter_id,
                            agent_name="fix_agent",
                            prompt_version=COMPRESS_PROMPT_VERSION,
                            messages=attempt_messages,
                            response_content=compressed_content or "",
                            usage=compress_usage or {},
                            latency_ms=attempt_latency_ms,
                            status="success",
                        )
                        compressed_text = (compressed_content or "").strip()
                        compressed_words = (
                            count_text_words(compressed_text)
                            if compressed_text
                            else content_words
                        )
                        if compressed_text and compressed_words < content_words:
                            content = compressed_text
                            content_words = compressed_words
                            accepted_any = True
                            last_compress_error = None
                            continue
                        last_compress_error = "本轮压缩稿未比当前稿更短，继续尝试下一轮。"
                        continue
                    # 逐段限额压缩兜底：整章压缩对严重超长稿（原始约 1500 字以上）常常只删几十字；
                    # 切成约 500 字的片段后给每段明确字数预算，模型对短文本的字数控制明显更稳定。
                    chunk_pass_count = 0
                    if not compress_aborted and content_words > max_words:
                        for chunk_pass in range(1, 3):
                            if content_words <= max_words:
                                break
                            chunk_pass_count = chunk_pass
                            chunks = _split_compression_chunks(content)
                            if not chunks:
                                break
                            target_total = _chunk_target_words(compress_bounds)
                            ratio = target_total / max(1, content_words)
                            compressed_chunks: list[str] = []
                            pass_failed = False
                            for chunk_index, chunk_text in enumerate(chunks, start=1):
                                if cancel_token is not None:
                                    cancel_token.raise_if_cancelled()
                                chunk_words = count_text_words(chunk_text)
                                if chunk_words <= 40:
                                    compressed_chunks.append(chunk_text)
                                    continue
                                budget_words = max(40, int(chunk_words * ratio))
                                chunk_messages = ReviewAgent.build_chunk_compress_messages(
                                    project=project,
                                    chapter=chapter,
                                    chunk_text=chunk_text,
                                    budget_words=budget_words,
                                    chunk_index=chunk_index,
                                    total_chunks=len(chunks),
                                )
                                chunk_started = time.perf_counter()
                                chunk_output: str | None = None
                                chunk_error: str | None = None
                                chunk_usage: dict[str, Any] | None = None
                                try:
                                    chunk_output, chunk_usage = await llm_gateway.chat(
                                        chunk_messages,
                                        temperature=0.2,
                                        max_tokens=generation_settings_service.get_main_output_tokens(),
                                        role="compress",
                                    )
                                except generation_control.GenerationCancelled:
                                    raise
                                except Exception as exc:  # noqa: BLE001 - 分块失败则保留本轮原稿
                                    chunk_error = str(exc)
                                chunk_latency_ms = int((time.perf_counter() - chunk_started) * 1000)
                                compress_attempts += 1
                                if chunk_error is not None:
                                    record_model_trace(
                                        project_id=project_id,
                                        chapter_id=chapter_id,
                                        agent_name="fix_agent",
                                        prompt_version=COMPRESS_PROMPT_VERSION,
                                        messages=chunk_messages,
                                        latency_ms=chunk_latency_ms,
                                        status="failed",
                                        error_message=chunk_error,
                                    )
                                    last_compress_error = f"分块压缩失败：{chunk_error}"
                                    pass_failed = True
                                    break
                                record_model_trace(
                                    project_id=project_id,
                                    chapter_id=chapter_id,
                                    agent_name="fix_agent",
                                    prompt_version=COMPRESS_PROMPT_VERSION,
                                    messages=chunk_messages,
                                    response_content=chunk_output or "",
                                    usage=chunk_usage or {},
                                    latency_ms=chunk_latency_ms,
                                    status="success",
                                )
                                candidate_text = (chunk_output or "").strip()
                                candidate_words = (
                                    count_text_words(candidate_text)
                                    if candidate_text
                                    else chunk_words
                                )
                                if candidate_text and candidate_words < chunk_words:
                                    compressed_chunks.append(candidate_text)
                                else:
                                    compressed_chunks.append(chunk_text)
                            if pass_failed:
                                break
                            candidate_content = "\n".join(compressed_chunks).strip()
                            candidate_total = count_text_words(candidate_content)
                            if candidate_content and candidate_total < content_words:
                                content = candidate_content
                                content_words = candidate_total
                                accepted_any = True
                                last_compress_error = None
                                # 一轮已压到上限以内就不再继续；仍超则进入下一轮更紧预算
                                if content_words <= max_words:
                                    break
                                continue
                            last_compress_error = "分块压缩未使总字数变短，已停止继续压缩。"
                            break
                    if content_words > max_words:
                        if last_compress_error is None:
                            suffix = f"（含 {chunk_pass_count} 轮分块压缩）" if chunk_pass_count else ""
                            last_compress_error = (
                                f"经过 {compress_attempts} 次压缩仍超出上限 {content_words - max_words} 字{suffix}。"
                            )
                    if accepted_any and content_words <= max_words:
                        compress_message = f"自动压缩完成：{before_words}→{content_words} 字"
                    elif accepted_any:
                        compress_message = (
                            f"已自动压缩 {before_words}→{content_words} 字，"
                            f"仍超上限 {content_words - max_words} 字。"
                        )
                    else:
                        compress_message = last_compress_error or "压缩未生效，已保留原修复稿。"
                    yield "length_compress_done", {
                        "chapter_id": chapter_id,
                        "round_no": review.round_no,
                        "fix_round": fix_count + 1,
                        "accepted": accepted_any,
                        "attempts": compress_attempts,
                        "before_words": before_words,
                        "after_words": content_words,
                        "target_max_words": max_words,
                        "within_limit": content_words <= max_words,
                        "error": last_compress_error,
                        "message": compress_message,
                    }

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
                        **({"issue_closure": last_issue_closure} if last_issue_closure else {}),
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
                    model_name=used_fix_model,
                    review_id=review.id,
                    blueprint_version_id=blueprint_version_id,
                    prompt_version=used_prompt_version,
                    fix_mode="targeted" if used_targeted else "full_rewrite",
                )
                review.fix_version_id = version.id
                session.add(review)
                session.commit()

                # 定向修复的模型调用已在应用补丁时写入 Trace，这里只补写整章回退的保存 Trace。
                if not used_targeted:
                    record_model_trace(
                        project_id=project_id,
                        chapter_id=chapter_id,
                        agent_name="fix_agent",
                        prompt_version=used_prompt_version,
                        model_name=used_fix_model,
                        messages=used_messages,
                        response_content=generated_content,
                        usage=budget_service.estimate_usage(used_messages, generated_content),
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
                    "length_compressed": content != generated_content,
                    "fix_mode": "targeted" if used_targeted else "full_rewrite",
                    "patches_applied": applied_patch_count,
                }

            raise AutoFixLoopError("自动修复循环异常结束")

    except generation_control.GenerationCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - SSE 需要把错误发送给前端
        yield "error", {"message": str(exc)}
