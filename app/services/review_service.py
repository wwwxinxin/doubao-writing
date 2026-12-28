from __future__ import annotations

import json
import re
from typing import Any

from sqlmodel import Session, desc, select

from app.agents.base import count_text_words
from app.agents.review_agent import REVIEW_PROMPT_VERSION
from app.models import Chapter, ChapterReview, ChapterVersion

CONTENT_VERSION_KINDS = {"manual_save", "ai_generated", "ai_fixed", "ai_polished"}
SEVERITIES = {"blocker", "major", "minor"}
FIX_SCOPE_LEVELS: dict[str, set[str]] = {
    "blocker_only": {"blocker"},
    "blocker_major": {"blocker", "major"},
    "all": {"blocker", "major", "minor"},
}
CATEGORIES = {
    "blueprint",
    "continuity",
    "character",
    "pacing",
    "foreshadow",
    "dialogue",
    "prose",
    "other",
}


def get_current_content_version(
    session: Session,
    chapter: Chapter,
) -> ChapterVersion | None:
    """读取章节当前正在展示的正文版本，优先使用 current_version_id。

    自动修复回退到较优历史版本后，最新版本号仍可能是更差的修复稿；
    审稿/继续修复必须读取 current_version_id，避免又改回被回退的版本。
    """
    if chapter.current_version_id:
        version = session.get(ChapterVersion, chapter.current_version_id)
        if version is not None and version.content_md is not None:
            return version
    return get_latest_content_version(session, chapter.id)


def get_latest_content_version(
    session: Session,
    chapter_id: str,
) -> ChapterVersion | None:
    statement = (
        select(ChapterVersion)
        .where(
            ChapterVersion.chapter_id == chapter_id,
            ChapterVersion.kind.in_(CONTENT_VERSION_KINDS),
            ChapterVersion.content_md.is_not(None),
        )
        .order_by(desc(ChapterVersion.version_no))
    )
    return session.exec(statement).first()


def get_latest_review(session: Session, chapter_id: str) -> ChapterReview | None:
    return session.exec(
        select(ChapterReview)
        .where(ChapterReview.chapter_id == chapter_id)
        .order_by(desc(ChapterReview.round_no), desc(ChapterReview.created_at))
    ).first()


def normalize_review(
    data: dict[str, Any],
    ignored_categories: list[str] | set[str] | tuple[str, ...] | None = None,
    severity_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    ignored = {
        str(category).strip().lower()
        for category in (ignored_categories or [])
        if str(category).strip()
    }
    overrides = {
        str(category).strip().lower(): str(severity).strip().lower()
        for category, severity in (severity_overrides or {}).items()
        if str(category).strip().lower() in CATEGORIES
        and str(severity).strip().lower() in SEVERITIES
    }
    try:
        score = int(data.get("score", 0))
    except (TypeError, ValueError):
        score = 0
    score = max(0, min(100, score))

    raw_issues = data.get("issues") if isinstance(data.get("issues"), list) else []
    issues: list[dict[str, str]] = []
    has_major = False

    for item in raw_issues:
        if not isinstance(item, dict):
            continue
        description = str(item.get("description") or "").strip()
        evidence = str(item.get("evidence") or "").strip()
        if not description:
            description = evidence
        if not description:
            continue

        severity = str(item.get("severity") or "minor").strip().lower()
        if severity not in SEVERITIES:
            severity = "minor"
        category = str(item.get("category") or "other").strip().lower()
        if category not in CATEGORIES:
            category = "other"
        if category in ignored:
            continue

        severity = overrides.get(category, severity)

        if severity in {"blocker", "major"}:
            has_major = True

        issues.append(
            {
                "severity": severity,
                "category": category,
                "description": description,
                "evidence": evidence,
                "suggestion": str(item.get("suggestion") or "").strip(),
            }
        )

    model_passed = bool(data.get("passed"))
    issues, _removed = dedupe_issues(issues)
    has_major = any(issue.get("severity") in {"blocker", "major"} for issue in issues)
    passed = model_passed and score >= 80 and not has_major

    previous_checks: list[dict[str, str]] = []
    raw_checks = (
        data.get("previous_issue_checks")
        if isinstance(data.get("previous_issue_checks"), list)
        else []
    )
    for item in raw_checks:
        if not isinstance(item, dict):
            continue
        fingerprint = str(item.get("fingerprint") or "").strip()
        if not fingerprint:
            continue
        status = str(item.get("status") or "uncertain").strip().lower()
        if status not in {"resolved", "persists", "uncertain"}:
            status = "uncertain"
        previous_checks.append(
            {
                "fingerprint": fingerprint,
                "status": status,
                "note": str(item.get("note") or "").strip()[:400],
            }
        )

    return {
        "score": score,
        "passed": passed,
        "summary": str(data.get("summary") or "").strip(),
        "issues": issues,
        "previous_issue_checks": previous_checks,
    }


def _normalize_issue_text(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip().lower()
    text = re.sub(r"[，。！？、；：,.!?;:（）()【】\[\]“”\"'‘’]", "", text)
    # 中文描述中空格差异不应造成去重失败；英文也按紧凑形式比较。
    return re.sub(r"\s+", "", text)


def issue_fingerprint(issue: dict[str, Any]) -> str:
    """生成跨轮次稳定的问题指纹，用于去重与自动修复收敛判断。"""
    severity = str(issue.get("severity") or "minor").strip().lower()
    category = str(issue.get("category") or "other").strip().lower()
    description = _normalize_issue_text(issue.get("description"))[:160]
    if not description:
        description = _normalize_issue_text(issue.get("evidence"))[:160]
    return f"{severity}|{category}|{description}"


def dedupe_issues(
    issues: list[Any] | None,
) -> tuple[list[dict[str, Any]], int]:
    """按指纹去重，保留第一次出现的问题。"""
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    removed = 0
    for item in issues or []:
        if not isinstance(item, dict):
            continue
        fingerprint = issue_fingerprint(item)
        if fingerprint in seen:
            removed += 1
            continue
        seen.add(fingerprint)
        result.append(item)
    return result, removed


def count_blocking_issues(issues: list[Any] | None) -> int:
    return sum(
        1
        for item in issues or []
        if isinstance(item, dict) and item.get("severity") in {"blocker", "major"}
    )


CONSENSUS_RECHECK_MIN_SCORE = 75


def should_consensus_recheck(
    normalized: dict[str, Any],
    precheck_issues: list[Any] | None = None,
) -> bool:
    """判断是否需要二次复判：仅在模型审稿“接近通过”时触发。

    条件：首次未通过、仅剩 1 个 blocker/major、评分 >= 75，且本地确定性预检
    没有 blocker/major（客观规则问题不能被二次复判推翻）。
    """
    if normalized.get("passed"):
        return False
    try:
        score = int(normalized.get("score") or 0)
    except (TypeError, ValueError):
        score = 0
    if score < CONSENSUS_RECHECK_MIN_SCORE:
        return False
    if count_blocking_issues(precheck_issues) > 0:
        return False
    issues = normalized.get("issues") or []
    return count_blocking_issues(issues) == 1


def build_unresolved_issue_view(
    issues: list[Any] | None,
    *,
    limit: int = 12,
) -> list[dict[str, str]]:
    """把仍未解决的问题裁剪成适合任务结果 / 前端提示的结构。"""
    unique, _ = dedupe_issues(issues)
    priority = {"blocker": 0, "major": 1, "minor": 2}
    ordered = sorted(
        unique,
        key=lambda item: priority.get(str(item.get("severity") or "minor"), 3),
    )
    view: list[dict[str, str]] = []
    for item in ordered[:limit]:
        view.append(
            {
                "severity": str(item.get("severity") or "minor"),
                "category": str(item.get("category") or "other"),
                "description": _trim_text(item.get("description"), 300),
                "evidence": _trim_text(item.get("evidence"), 180),
                "suggestion": _trim_text(item.get("suggestion"), 240),
                "fingerprint": issue_fingerprint(item),
            }
        )
    return view


def blocking_issue_view(issues: list[Any] | None, *, limit: int = 16) -> list[dict[str, str]]:
    """返回带 fingerprint 的 blocker/major 问题清单，供下一轮审稿逐项复核。"""
    unique, _ = dedupe_issues(issues)
    priority = {"blocker": 0, "major": 1}
    ordered = sorted(
        [
            item
            for item in unique
            if item.get("severity") in {"blocker", "major"}
        ],
        key=lambda item: priority.get(str(item.get("severity") or "major"), 2),
    )
    return [
        {
            "severity": str(item.get("severity") or "major"),
            "category": str(item.get("category") or "other"),
            "description": _trim_text(item.get("description"), 300),
            "evidence": _trim_text(item.get("evidence"), 180),
            "suggestion": _trim_text(item.get("suggestion"), 240),
            "fingerprint": issue_fingerprint(item),
        }
        for item in ordered[:limit]
    ]


def build_issue_closure(
    previous_issues: list[dict[str, Any]] | None,
    current_issues: list[dict[str, Any]] | None,
    checks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """计算上一轮 blocker/major 在修复后的逐项复核结果。

    优先采用审稿模型返回的 previous_issue_checks；若模型只重写问题描述导致指纹变化，
    则以模型复核状态为准；模型没有给出复核时，以新旧问题指纹差异兜底。
    """
    prev_view = blocking_issue_view(previous_issues, limit=40)
    curr_view = blocking_issue_view(current_issues, limit=40)
    curr_by_fp = {item["fingerprint"]: item for item in curr_view}
    check_by_fp: dict[str, dict[str, Any]] = {}
    for check in checks or []:
        if not isinstance(check, dict):
            continue
        fp = str(check.get("fingerprint") or "").strip()
        if fp and fp not in check_by_fp:
            check_by_fp[fp] = check
    prev_fps = {item["fingerprint"] for item in prev_view}
    items: list[dict[str, Any]] = []
    for prev in prev_view:
        fp = prev["fingerprint"]
        check = check_by_fp.get(fp)
        if fp in curr_by_fp:
            status = "persists"
            note = (check or {}).get("note") or "本轮审稿仍报告同一问题。"
        elif check:
            status = str(check.get("status") or "uncertain").lower()
            if status not in {"resolved", "persists", "uncertain"}:
                status = "uncertain"
            note = str(check.get("note") or "").strip()
        else:
            status = "resolved"
            note = "本轮 blocker/major 指纹清单中已不再出现。"
        items.append(
            {
                "fingerprint": fp,
                "severity": prev["severity"],
                "category": prev["category"],
                "description": prev["description"],
                "status": status,
                "status_label": {
                    "resolved": "已解决",
                    "persists": "仍存在",
                    "uncertain": "待人工确认",
                }.get(status, status),
                "note": _trim_text(note, 240),
            }
        )
    new_blocking = [item for item in curr_view if item["fingerprint"] not in prev_fps]
    return {
        "previous_count": len(prev_view),
        "resolved_count": sum(1 for item in items if item["status"] == "resolved"),
        "persists_count": sum(1 for item in items if item["status"] == "persists"),
        "uncertain_count": sum(1 for item in items if item["status"] == "uncertain"),
        "new_blocking_count": len(new_blocking),
        "items": items,
        "new_blocking": new_blocking,
    }


def select_actionable_issues(
    review_data: dict[str, Any],
    fix_scope: str = "blocker_major",
) -> tuple[list[dict[str, str]], int]:
    """按自动修复策略筛选允许送入修复模型的问题。"""
    allowed = FIX_SCOPE_LEVELS.get(fix_scope, FIX_SCOPE_LEVELS["blocker_major"])
    issues = review_data.get("issues") if isinstance(review_data.get("issues"), list) else []
    actionable = [
        issue
        for issue in issues
        if isinstance(issue, dict) and issue.get("severity") in allowed
    ]
    return actionable, len(issues) - len(actionable)



LENGTH_CLAIM_RE = re.compile(
    r"字数|篇幅|超长|过长|冗长|超出.{0,8}上限|超过.{0,8}上限|压缩.{0,8}字|"
    r"\d{3,4}\s*[—\-–~至到]\s*\d{3,4}\s*字|目标字数|章节长度"
)
LENGTH_OVER_RE = re.compile(
    r"超长|超出|超过|过长|冗长|压缩|删减|篇幅.{0,10}(超|过长|超出|冗长|不足)|字数.{0,10}(超|过多|不足)"
)


def _is_model_length_issue(issue: dict[str, Any]) -> bool:
    if not isinstance(issue, dict):
        return False
    category = str(issue.get("category") or "").strip().lower()
    if category not in {"pacing", "blueprint", "other"}:
        return False
    text = " ".join(
        str(issue.get(key) or "") for key in ("description", "evidence", "suggestion")
    )
    return bool(LENGTH_CLAIM_RE.search(text) and LENGTH_OVER_RE.search(text))


def reconcile_length_issues(
    normalized: dict[str, Any],
    draft_text: str,
    bounds: tuple[int, int] | None,
) -> dict[str, Any]:
    """以程序实测字数为准校正模型对篇幅的超限误判。

    - 实测未超过硬上限：移除模型的“篇幅超限/字数过多”问题；
    - 轻微超出（≤10%）：把这类问题降为 minor，交由本地前置检查统一记录；
    - 明显超出（>10%）：保留模型问题，本地前置检查也会追加 major。
    仅在模型确实给出超限意见时调整，不额外制造问题。
    """
    if not bounds:
        return normalized
    low, high = bounds
    actual_words = count_text_words(draft_text or "")
    issues = [dict(item) for item in (normalized.get("issues") or []) if isinstance(item, dict)]
    before_major = any(issue.get("severity") in {"blocker", "major"} for issue in issues)
    kept: list[dict[str, Any]] = []
    removed = 0
    downgraded = 0
    for issue in issues:
        if _is_model_length_issue(issue):
            # 只处理“超长/过多”方向；不足方向不在这里动
            text = " ".join(str(issue.get(key) or "") for key in ("description", "evidence", "suggestion"))
            if re.search(r"不足|偏短|过短|太少|字数不够", text) and actual_words >= low:
                kept.append(issue)
                continue
            if actual_words <= high:
                removed += 1
                continue
            if actual_words <= int(high * 1.1) and issue.get("severity") in {"blocker", "major"}:
                issue["severity"] = "minor"
                downgraded += 1
        kept.append(issue)
    if removed == 0 and downgraded == 0:
        return normalized
    merged = dict(normalized)
    merged["issues"] = kept
    has_major_after = any(issue.get("severity") in {"blocker", "major"} for issue in kept)
    try:
        score = int(merged.get("score") or 0)
    except (TypeError, ValueError):
        score = 0
    if (removed or downgraded) and before_major and not has_major_after:
        passed = score >= 80
    else:
        passed = bool(merged.get("passed")) and score >= 80 and not has_major_after
    merged["passed"] = passed
    note = ""
    if removed:
        note = (
            f"本地字数核对：程序实测 {actual_words} 字（目标上限 {high} 字），"
            f"已移除 {removed} 条与实测不符的篇幅超限判断。"
        )
    elif downgraded:
        note = (
            f"本地字数核对：程序实测 {actual_words} 字（略超上限 {high} 字，超幅≤10%），"
            f"已将 {downgraded} 条字数问题降为 minor。"
        )
    summary = str(merged.get("summary") or "").strip()
    if note:
        merged["summary"] = f"{summary} {note}".strip()
    return merged

def merge_precheck_issues(
    normalized: dict[str, Any],
    precheck_issues: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """把本地前置检查问题并入模型审稿结果，并重新计算是否通过。"""
    extra = [item for item in (precheck_issues or []) if isinstance(item, dict)]
    if not extra:
        return normalized
    merged = dict(normalized)
    issues = list(normalized.get("issues") or [])
    issues.extend(extra)
    issues, _removed = dedupe_issues(issues)
    has_major = any(
        isinstance(issue, dict) and issue.get("severity") in {"blocker", "major"}
        for issue in issues
    )
    merged["issues"] = issues
    merged["passed"] = bool(normalized.get("passed")) and not has_major
    summary = str(merged.get("summary") or "").strip()
    note = f"本地前置检查发现 {len(extra)} 项问题。"
    merged["summary"] = f"{summary} {note}".strip() if summary else note
    return merged


def _trim_text(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[:limit]
    return text[: max(0, limit - 1)].rstrip() + "…"


def build_fix_review_view(
    review_data: dict[str, Any],
    max_chars: int = 12000,
) -> dict[str, Any]:
    """按“修复视图字数”预算裁剪审稿报告，避免超长意见挤爆修复上下文。"""
    limit = max(1000, int(max_chars or 12000))
    raw_issues = [
        item for item in (review_data.get("issues") or []) if isinstance(item, dict)
    ]
    priority = {"blocker": 0, "major": 1, "minor": 2}
    ordered_issues = sorted(
        raw_issues,
        key=lambda item: priority.get(str(item.get("severity") or "minor"), 3),
    )

    def build(scale: float, keep_count: int) -> dict[str, Any]:
        summary_limit = max(80, int(1400 * scale))
        desc_limit = max(120, int(900 * scale))
        evidence_limit = max(60, int(500 * scale))
        suggestion_limit = max(80, int(650 * scale))
        view = {
            "score": review_data.get("score"),
            "passed": review_data.get("passed"),
            "summary": _trim_text(review_data.get("summary"), summary_limit),
            "issues": [
                {
                    "severity": item.get("severity", "minor"),
                    "category": item.get("category", "other"),
                    "description": _trim_text(item.get("description"), desc_limit),
                    "evidence": _trim_text(item.get("evidence"), evidence_limit),
                    "suggestion": _trim_text(item.get("suggestion"), suggestion_limit),
                }
                for item in ordered_issues[:keep_count]
            ],
        }
        return view

    def serialized_size(view: dict[str, Any]) -> int:
        return len(json.dumps(view, ensure_ascii=False, default=str))

    if serialized_size(build(1.0, len(ordered_issues))) <= limit:
        return build(1.0, len(ordered_issues))

    scale = 1.0
    keep_count = len(ordered_issues)
    best = build(scale, keep_count)
    for _ in range(18):
        scale = max(0.12, scale * 0.72)
        candidate = build(scale, keep_count)
        if serialized_size(candidate) <= limit:
            return candidate
        best = candidate
    while keep_count > 1:
        keep_count -= 1
        candidate = build(scale, keep_count)
        if serialized_size(candidate) <= limit:
            return candidate
        best = candidate
    # 极端情况下继续压缩摘要与首条问题，保证不超过预算。
    while serialized_size(best) > limit:
        summary = best.get("summary") or ""
        if len(summary) > 40:
            best["summary"] = _trim_text(summary, max(40, len(summary) // 2))
            continue
        issue = best["issues"][0] if best.get("issues") else None
        if issue:
            changed = False
            for field in ("description", "evidence", "suggestion"):
                value = issue.get(field) or ""
                if len(value) > 40:
                    issue[field] = _trim_text(value, max(40, len(value) // 2))
                    changed = True
            if changed:
                continue
        break
    return best


def create_review(
    session: Session,
    *,
    chapter: Chapter,
    draft_version: ChapterVersion | None,
    normalized: dict[str, Any],
    model_name: str | None,
    meta: dict[str, Any] | None = None,
) -> ChapterReview:
    latest = get_latest_review(session, chapter.id)
    round_no = (latest.round_no + 1) if latest else 1

    review = ChapterReview(
        project_id=chapter.project_id,
        chapter_id=chapter.id,
        draft_version_id=draft_version.id if draft_version else None,
        round_no=round_no,
        status="completed",
        score=normalized["score"],
        passed=normalized["passed"],
        summary=normalized["summary"],
        issues_json=json.dumps(normalized["issues"], ensure_ascii=False),
        prompt_version=REVIEW_PROMPT_VERSION,
        model_name=model_name,
        meta_json=json.dumps(meta or {}, ensure_ascii=False),
    )
    session.add(review)
    session.commit()
    session.refresh(review)
    return review


def review_to_dict(review: ChapterReview) -> dict[str, Any]:
    try:
        issues = json.loads(review.issues_json or "[]")
    except json.JSONDecodeError:
        issues = []
    try:
        meta = json.loads(getattr(review, "meta_json", "") or "{}")
    except (json.JSONDecodeError, TypeError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return {
        "id": review.id,
        "chapter_id": review.chapter_id,
        "draft_version_id": review.draft_version_id,
        "fix_version_id": review.fix_version_id,
        "round_no": review.round_no,
        "status": review.status,
        "score": review.score,
        "passed": review.passed,
        "summary": review.summary,
        "issues": issues if isinstance(issues, list) else [],
        "prompt_version": review.prompt_version,
        "model_name": review.model_name,
        "created_at": review.created_at,
        "consensus_recheck": meta.get("consensus_recheck") if isinstance(meta.get("consensus_recheck"), dict) else None,
    }
