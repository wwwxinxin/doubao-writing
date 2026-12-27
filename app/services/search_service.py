from __future__ import annotations

import re
from typing import Any

from sqlmodel import Session, select

from app.models import Chapter, ChapterVersion

_VERSION_KIND_NAMES = {
    "manual_save": "手动保存",
    "ai_generated": "AI 正文",
    "ai_fixed": "AI 修复",
    "ai_polished": "AI 润色",
    "blueprint": "蓝图快照",
}


def query_terms(query: str) -> set[str]:
    """中文二元组 + 英文/数字词，适配无分词依赖的本地检索。"""
    lowered = (query or "").lower().strip()
    terms = set(re.findall(r"[a-z0-9_]{2,}", lowered))
    for run in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(run) == 1:
            terms.add(run)
        else:
            terms.update(run[index : index + 2] for index in range(len(run) - 1))
    return terms


def _normalize_text(content: str) -> str:
    text = content or ""
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"[#>*`_~|-]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def make_snippet(content: str, query: str, terms: set[str], radius: int = 72) -> str:
    text = _normalize_text(content)
    if not text:
        return ""

    lower = text.lower()
    query_lower = query.strip().lower()
    position = lower.find(query_lower) if query_lower else -1

    if position < 0:
        positions = [lower.find(term) for term in terms if term]
        positions = [item for item in positions if item >= 0]
        position = min(positions) if positions else 0

    start = max(0, position - radius)
    end = min(len(text), position + len(query) + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return prefix + text[start:end].strip() + suffix


def _score_content(
    content: str,
    query_lower: str,
    terms: set[str],
    title: str | None,
) -> tuple[float, int]:
    if not content:
        return 0.0, 0

    lower = content.lower()
    exact_count = lower.count(query_lower) if query_lower else 0
    term_hits = 0
    distinct_hits = 0

    for term in terms:
        count = lower.count(term)
        if count:
            distinct_hits += 1
            term_hits += min(count, 8)

    title_lower = (title or "").lower()
    title_bonus = 0.0
    if query_lower and query_lower in title_lower:
        title_bonus = 8.0
    elif any(term in title_lower for term in terms):
        title_bonus = 1.5

    score = exact_count * 10.0 + distinct_hits * 2.2 + min(term_hits, 20) * 0.25 + title_bonus
    return score, exact_count + term_hits


def _version_payload(
    chapter: Chapter,
    version: ChapterVersion,
    snippet: str,
    score: float,
    match_count: int,
) -> dict[str, Any]:
    return {
        "chapter_id": chapter.id,
        "chapter_no": chapter.chapter_no,
        "chapter_title": chapter.title or "未命名",
        "version_id": version.id,
        "version_no": version.version_no,
        "version_kind": version.kind,
        "version_kind_label": _VERSION_KIND_NAMES.get(version.kind, version.kind),
        "created_at": version.created_at.isoformat() if version.created_at else None,
        "score": round(score, 3),
        "match_count": match_count,
        "snippet": snippet,
    }


def search_project_content(
    session: Session,
    project_id: str,
    query: str,
    *,
    scope: str = "current",
    limit: int = 20,
) -> dict[str, Any]:
    query = (query or "").strip()
    if not query:
        return {"query": query, "scope": scope, "total": 0, "items": []}

    terms = query_terms(query)
    query_lower = query.lower()
    limit = max(1, min(int(limit or 20), 100))

    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project_id)
        .order_by(Chapter.chapter_no.asc())
    ).all()
    chapter_map = {chapter.id: chapter for chapter in chapters}

    if not chapter_map:
        return {"query": query, "scope": scope, "total": 0, "items": []}

    versions = session.exec(
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id.in_(list(chapter_map.keys())))
        .order_by(ChapterVersion.chapter_id.asc(), ChapterVersion.version_no.desc())
    ).all()

    versions_by_chapter: dict[str, list[ChapterVersion]] = {}
    for version in versions:
        versions_by_chapter.setdefault(version.chapter_id, []).append(version)

    candidates: list[tuple[float, dict[str, Any]]] = []

    if scope == "versions":
        candidate_versions = [
            version
            for chapter_versions in versions_by_chapter.values()
            for version in chapter_versions
            if (version.content_md or "").strip()
        ]
    else:
        candidate_versions = []
        for chapter in chapters:
            chapter_versions = versions_by_chapter.get(chapter.id, [])
            if not chapter_versions:
                continue
            current = None
            if chapter.current_version_id:
                current = next(
                    (item for item in chapter_versions if item.id == chapter.current_version_id),
                    None,
                )
            candidate_versions.append(current or chapter_versions[0])

    for version in candidate_versions:
        chapter = chapter_map.get(version.chapter_id)
        if chapter is None:
            continue
        content = version.content_md or ""
        score, match_count = _score_content(content, query_lower, terms, chapter.title)
        if score <= 0 or match_count <= 0:
            continue

        snippet = make_snippet(content, query, terms)
        candidates.append(
            (
                score,
                _version_payload(chapter, version, snippet, score, match_count),
            )
        )

    candidates.sort(
        key=lambda item: (
            item[0],
            item[1]["chapter_no"],
            item[1]["version_no"],
        ),
        reverse=True,
    )
    items = [payload for _, payload in candidates[:limit]]

    return {
        "query": query,
        "scope": scope,
        "total": len(candidates),
        "items": items,
    }
