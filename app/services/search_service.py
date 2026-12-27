from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from collections import OrderedDict
from typing import Any

from sqlmodel import Session, select

from app.agents.search_agent import (
    SEMANTIC_MAX_CANDIDATES,
    SEMANTIC_SEARCH_AGENT_NAME,
    SEMANTIC_SEARCH_PROMPT_VERSION,
    SemanticSearchAgent,
    SemanticSearchAgentError,
)
from app.llm.gateway import ModelNotConfiguredError, format_model_error, llm_gateway
from app.models import Chapter, ChapterVersion, Project
from app.services.trace_service import record_model_trace

_VERSION_KIND_NAMES = {
    "manual_save": "手动保存",
    "ai_generated": "AI 正文",
    "ai_fixed": "AI 修复",
    "ai_polished": "AI 润色",
    "blueprint": "蓝图快照",
}

# AI 语义检索的进程内短期缓存：相同查询、相同正文候选和相同模型配置直接复用，
# 不重复消耗模型调用；正文增删改或模型设置变化时由内容指纹自动失效。
SEMANTIC_CACHE_TTL_SECONDS = 120.0
SEMANTIC_CACHE_MAX_ENTRIES = 32
_SEMANTIC_CACHE: "OrderedDict[str, tuple[float, dict[str, Any]]]" = OrderedDict()


def clear_semantic_search_cache() -> None:
    _SEMANTIC_CACHE.clear()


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


def _project_search_snapshot(
    session: Session,
    project_id: str,
    scope: str,
) -> tuple[list[Chapter], dict[str, Chapter], list[ChapterVersion]]:
    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project_id)
        .order_by(Chapter.chapter_no.asc())
    ).all()
    chapter_map = {chapter.id: chapter for chapter in chapters}
    if not chapter_map:
        return list(chapters), chapter_map, []

    versions = session.exec(
        select(ChapterVersion)
        .where(ChapterVersion.chapter_id.in_(list(chapter_map.keys())))
        .order_by(ChapterVersion.chapter_id.asc(), ChapterVersion.version_no.desc())
    ).all()

    versions_by_chapter: dict[str, list[ChapterVersion]] = {}
    for version in versions:
        versions_by_chapter.setdefault(version.chapter_id, []).append(version)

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

    return list(chapters), chapter_map, candidate_versions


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
        return {"query": query, "scope": scope, "mode": "keyword", "total": 0, "items": []}

    terms = query_terms(query)
    query_lower = query.lower()
    limit = max(1, min(int(limit or 20), 100))

    chapters, chapter_map, candidate_versions = _project_search_snapshot(session, project_id, scope)
    if not chapter_map:
        return {"query": query, "scope": scope, "mode": "keyword", "total": 0, "items": []}

    candidates: list[tuple[float, dict[str, Any]]] = []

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
        "mode": "keyword",
        "total": len(candidates),
        "items": items,
    }


def _compact_notice(text: str, limit: int = 180) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1] + "…"
    return cleaned


def _semantic_cache_key(
    session: Session,
    project_id: str,
    query: str,
    scope: str,
    limit: int,
) -> str:
    chapters, _, candidate_versions = _project_search_snapshot(session, project_id, scope)
    snapshot = {
        "project_id": project_id,
        "query": query,
        "scope": scope,
        "limit": limit,
        "prompt_version": SEMANTIC_SEARCH_PROMPT_VERSION,
        "model": llm_gateway.model or "",
        "base_url": llm_gateway.base_url or "",
        "chapters": [
            [chapter.id, chapter.chapter_no, chapter.title or "", chapter.current_version_id or ""]
            for chapter in chapters
        ],
        "versions": [
            [version.chapter_id, version.id, version.version_no, version.kind, version.content_hash or ""]
            for version in candidate_versions
        ],
    }
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _semantic_cache_get(key: str) -> dict[str, Any] | None:
    entry = _SEMANTIC_CACHE.get(key)
    if entry is None:
        return None
    expires_at, payload = entry
    if expires_at <= time.monotonic():
        _SEMANTIC_CACHE.pop(key, None)
        return None
    _SEMANTIC_CACHE.move_to_end(key)
    return copy.deepcopy(payload)


def _semantic_cache_put(key: str, payload: dict[str, Any]) -> None:
    _SEMANTIC_CACHE[key] = (
        time.monotonic() + SEMANTIC_CACHE_TTL_SECONDS,
        copy.deepcopy(payload),
    )
    _SEMANTIC_CACHE.move_to_end(key)
    while len(_SEMANTIC_CACHE) > SEMANTIC_CACHE_MAX_ENTRIES:
        _SEMANTIC_CACHE.popitem(last=False)


def _semantic_meta(
    *,
    applied: bool,
    fallback: bool,
    interpretation: str = "",
    keywords: list[str] | None = None,
    candidate_count: int = 0,
    ranked_count: int = 0,
    expanded_count: int = 0,
    local_total: int = 0,
    latency_ms: int = 0,
    notice: str = "",
    cached: bool = False,
) -> dict[str, Any]:
    return {
        "applied": applied,
        "fallback": fallback,
        "interpretation": interpretation,
        "keywords": keywords or [],
        "candidate_count": candidate_count,
        "ranked_count": ranked_count,
        "expanded_count": expanded_count,
        "local_total": local_total,
        "latency_ms": latency_ms,
        "model": llm_gateway.model or "",
        "notice": notice,
        "cached": cached,
    }


async def search_project_content_semantic(
    session: Session,
    project: Project,
    query: str,
    *,
    scope: str = "current",
    limit: int = 20,
) -> dict[str, Any]:
    """AI 语义检索：查询理解 + 关键词扩展 + 候选重排，失败时回退本地关键词检索。"""
    query = (query or "").strip()
    limit = max(1, min(int(limit or 20), 100))
    cache_key = _semantic_cache_key(session, project.id, query, scope, limit) if query else ""
    if cache_key:
        cached_payload = _semantic_cache_get(cache_key)
        if cached_payload is not None:
            cached_payload["semantic"]["cached"] = True
            return cached_payload

    local = search_project_content(session, project.id, query, scope=scope, limit=limit)
    local_items: list[dict[str, Any]] = local["items"]
    local_total = int(local["total"])
    candidates = [
        {
            "id": f"c{index + 1}",
            "chapter_no": item.get("chapter_no"),
            "chapter_title": item.get("chapter_title") or "",
            "snippet": item.get("snippet") or "",
        }
        for index, item in enumerate(local_items[:SEMANTIC_MAX_CANDIDATES])
    ]
    candidate_map = {candidate["id"]: item for candidate, item in zip(candidates, local_items)}
    candidate_ids = set(candidate_map)
    local_pool_version_ids = {item["version_id"] for item in local_items[:SEMANTIC_MAX_CANDIDATES]}

    def fallback_payload(notice: str, latency_ms: int = 0) -> dict[str, Any]:
        return {
            "query": query,
            "scope": scope,
            "mode": "semantic",
            "total": local_total,
            "items": local_items,
            "semantic": _semantic_meta(
                applied=False,
                fallback=True,
                candidate_count=len(candidates),
                local_total=local_total,
                latency_ms=latency_ms,
                notice=_compact_notice(notice),
            ),
        }

    if not query:
        return fallback_payload("")

    messages = SemanticSearchAgent.build_messages(project, query, candidates, scope=scope)
    started = time.perf_counter()
    usage: dict[str, Any] | None = None
    try:
        content, usage = await llm_gateway.chat(
            messages,
            temperature=0.1,
            max_tokens=1400,
            json_mode=True,
        )
    except ModelNotConfiguredError:
        return fallback_payload("尚未配置模型，已使用本地关键词检索；配置模型后可用 AI 理解查询并重排片段。")
    except Exception as exc:  # noqa: BLE001 - AI 检索失败不能阻断本地搜索
        latency_ms = int((time.perf_counter() - started) * 1000)
        message = format_model_error(
            exc,
            base_url=llm_gateway.base_url,
            model=llm_gateway.model,
        )
        record_model_trace(
            project_id=project.id,
            agent_name=SEMANTIC_SEARCH_AGENT_NAME,
            prompt_version=SEMANTIC_SEARCH_PROMPT_VERSION,
            messages=messages,
            usage=usage,
            latency_ms=latency_ms,
            status="failed",
            error_message=str(exc),
        )
        return fallback_payload(
            f"AI 语义分析失败，已回退本地关键词检索：{message}",
            latency_ms=latency_ms,
        )

    latency_ms = int((time.perf_counter() - started) * 1000)
    try:
        data = SemanticSearchAgent.parse_json(content)
        normalized = SemanticSearchAgent.normalize_result(data, candidate_ids)
    except SemanticSearchAgentError as exc:
        record_model_trace(
            project_id=project.id,
            agent_name=SEMANTIC_SEARCH_AGENT_NAME,
            prompt_version=SEMANTIC_SEARCH_PROMPT_VERSION,
            messages=messages,
            response_content=content,
            usage=usage,
            latency_ms=latency_ms,
            status="parse_error",
            error_message=str(exc),
        )
        return fallback_payload(
            f"AI 语义分析结果无法解析，已回退本地关键词检索：{exc}",
            latency_ms=latency_ms,
        )

    record_model_trace(
        project_id=project.id,
        agent_name=SEMANTIC_SEARCH_AGENT_NAME,
        prompt_version=SEMANTIC_SEARCH_PROMPT_VERSION,
        messages=messages,
        response_content=content,
        usage=usage,
        latency_ms=latency_ms,
        status="success",
    )

    interpretation = normalized["interpretation"]
    keywords: list[str] = normalized["keywords"]
    ranked_ids = [item["id"] for item in normalized["ranking"]]
    ranked_items: list[dict[str, Any]] = []
    for rank in normalized["ranking"]:
        payload = dict(candidate_map[rank["id"]])
        payload["semantic_matched"] = "ranked"
        payload["semantic_score"] = rank["score"]
        payload["semantic_reason"] = rank["reason"]
        ranked_items.append(payload)

    expanded_items: list[dict[str, Any]] = []
    if keywords:
        expanded = search_project_content(
            session,
            project.id,
            " ".join(keywords),
            scope=scope,
            limit=limit,
        )
        seen_version_ids = {item["version_id"] for item in ranked_items}
        for item in expanded["items"]:
            if item["version_id"] in seen_version_ids or item["version_id"] in local_pool_version_ids:
                continue
            payload = dict(item)
            haystack = f"{payload.get('chapter_title') or ''}\n{payload.get('snippet') or ''}".lower()
            matched = [keyword for keyword in keywords if keyword.lower() in haystack]
            payload["semantic_matched"] = "expanded"
            payload["semantic_keywords"] = matched[:6]
            expanded_items.append(payload)
            seen_version_ids.add(payload["version_id"])

    items = (ranked_items + expanded_items)[:limit]
    result = {
        "query": query,
        "scope": scope,
        "mode": "semantic",
        "total": len(items),
        "items": items,
        "semantic": _semantic_meta(
            applied=True,
            fallback=False,
            interpretation=interpretation,
            keywords=keywords,
            candidate_count=len(candidates),
            ranked_count=len(ranked_items),
            expanded_count=len(expanded_items),
            local_total=local_total,
            latency_ms=latency_ms,
        ),
    }
    if cache_key:
        _semantic_cache_put(cache_key, result)
    return result
