from __future__ import annotations

import json
from typing import Any

from sqlmodel import Session, desc, select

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
                "evidence": str(item.get("evidence") or "").strip(),
                "suggestion": str(item.get("suggestion") or "").strip(),
            }
        )

    model_passed = bool(data.get("passed"))
    passed = model_passed and score >= 80 and not has_major

    return {
        "score": score,
        "passed": passed,
        "summary": str(data.get("summary") or "").strip(),
        "issues": issues,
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


def create_review(
    session: Session,
    *,
    chapter: Chapter,
    draft_version: ChapterVersion | None,
    normalized: dict[str, Any],
    model_name: str | None,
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
    }
