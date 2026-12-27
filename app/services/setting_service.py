from __future__ import annotations

import json
import re
from typing import Any

from sqlmodel import Session, select

from app.models import Chapter, SettingEntry, SettingRelationship
from app.services import character_state_service

CATEGORY_ORDER = ["character", "faction", "location", "item", "world"]
CATEGORY_LABELS = {
    "character": "人物",
    "faction": "势力",
    "location": "地点",
    "item": "物品",
    "world": "世界观",
}
STATUS_LABELS = {
    "character": {
        "active": "在场",
        "inactive": "退场",
        "dead": "死亡",
        "missing": "失踪",
        "unknown": "未知",
        "flashback": "回忆/提及",
    },
    "faction": {
        "active": "活跃",
        "inactive": "蛰伏",
        "destroyed": "覆灭",
        "hidden": "隐秘",
        "unknown": "未知",
    },
    "location": {
        "active": "正常",
        "destroyed": "毁坏",
        "sealed": "封闭",
        "hidden": "隐秘",
        "unknown": "未知",
    },
    "item": {
        "active": "完好/持有",
        "lost": "遗失",
        "destroyed": "毁坏",
        "sealed": "封印",
        "unknown": "未知",
    },
    "world": {
        "active": "生效",
        "hidden": "隐秘",
        "broken": "失效",
        "unknown": "未知",
    },
}
RELATION_STATUS_LABELS = {
    "active": "正常",
    "secret": "隐藏",
    "broken": "已破裂",
}


def normalize_tags(raw: Any) -> list[str]:
    if isinstance(raw, str):
        items = re.split(r"[,，、;；\n]+", raw)
    elif isinstance(raw, list):
        items = [str(item) for item in raw]
    else:
        items = []
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        text = item.strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text[:40])
    return result[:20]


def parse_tags(tags_json: str | None) -> list[str]:
    try:
        data = json.loads(tags_json or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    return [str(item).strip() for item in data if str(item).strip()][:20]


def tags_to_json(tags: list[str]) -> str:
    return json.dumps(normalize_tags(tags), ensure_ascii=False)


def status_label(category: str, status: str | None) -> str:
    if status == "archived":
        return "已归档"
    labels = STATUS_LABELS.get(category, {})
    return labels.get(status or "active", status or "未知")


def entry_to_dict(entry: SettingEntry, relation_count: int = 0) -> dict[str, Any]:
    return {
        "id": entry.id,
        "project_id": entry.project_id,
        "category": entry.category,
        "name": entry.name,
        "role": entry.role,
        "status": entry.status,
        "summary": entry.summary,
        "details": entry.details,
        "tags": parse_tags(entry.tags_json),
        "first_chapter_no": entry.first_chapter_no,
        "last_chapter_no": entry.last_chapter_no,
        "relation_count": relation_count,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
        "updated_at": entry.updated_at.isoformat() if entry.updated_at else None,
    }


def relationship_to_dict(
    relationship: SettingRelationship,
    entry_map: dict[str, SettingEntry],
) -> dict[str, Any]:
    source = entry_map.get(relationship.source_id)
    target = entry_map.get(relationship.target_id)
    return {
        "id": relationship.id,
        "project_id": relationship.project_id,
        "source_id": relationship.source_id,
        "target_id": relationship.target_id,
        "source_name": source.name if source else "已删除设定",
        "target_name": target.name if target else "已删除设定",
        "source_category": source.category if source else None,
        "target_category": target.category if target else None,
        "relation_type": relationship.relation_type,
        "description": relationship.description,
        "status": relationship.status,
        "created_at": relationship.created_at.isoformat() if relationship.created_at else None,
        "updated_at": relationship.updated_at.isoformat() if relationship.updated_at else None,
    }


def list_project_entries(session: Session, project_id: str) -> list[SettingEntry]:
    return list(
        session.exec(
            select(SettingEntry)
            .where(SettingEntry.project_id == project_id)
            .order_by(SettingEntry.category.asc(), SettingEntry.created_at.asc())
        ).all()
    )


def list_project_relationships(
    session: Session, project_id: str
) -> list[SettingRelationship]:
    return list(
        session.exec(
            select(SettingRelationship)
            .where(SettingRelationship.project_id == project_id)
            .order_by(SettingRelationship.created_at.asc())
        ).all()
    )


def build_library_payload(session: Session, project_id: str) -> dict[str, Any]:
    entries = list_project_entries(session, project_id)
    relationships = list_project_relationships(session, project_id)
    counts = {category: 0 for category in CATEGORY_ORDER}
    relation_counts: dict[str, int] = {}
    for entry in entries:
        counts[entry.category] = counts.get(entry.category, 0) + 1
    for relationship in relationships:
        relation_counts[relationship.source_id] = relation_counts.get(relationship.source_id, 0) + 1
        relation_counts[relationship.target_id] = relation_counts.get(relationship.target_id, 0) + 1
    entry_map = {entry.id: entry for entry in entries}
    ordered_entries = sorted(
        entries,
        key=lambda item: (
            CATEGORY_ORDER.index(item.category) if item.category in CATEGORY_ORDER else 99,
            item.created_at.isoformat() if item.created_at else "",
        ),
    )
    category_rank = {category: index for index, category in enumerate(CATEGORY_ORDER)}
    ordered_entries.sort(key=lambda item: category_rank.get(item.category, 99))
    return {
        "entries": [
            entry_to_dict(entry, relation_counts.get(entry.id, 0)) for entry in ordered_entries
        ],
        "relationships": [
            relationship_to_dict(relationship, entry_map) for relationship in relationships
        ],
        "counts": {
            "total": len(entries),
            "character": counts.get("character", 0),
            "faction": counts.get("faction", 0),
            "location": counts.get("location", 0),
            "item": counts.get("item", 0),
            "world": counts.get("world", 0),
            "relationship": len(relationships),
        },
    }


def build_settings_stats(session: Session, project_id: str) -> dict[str, Any]:
    payload = build_library_payload(session, project_id)
    entries = list_project_entries(session, project_id)
    archived_count = sum(1 for entry in entries if entry.status == "archived")
    return {
        "entry_count": payload["counts"]["total"],
        "archived_entry_count": archived_count,
        "active_entry_count": max(0, payload["counts"]["total"] - archived_count),
        "relationship_count": payload["counts"]["relationship"],
        "by_category": {
            key: payload["counts"][key] for key in [*CATEGORY_ORDER, "relationship"]
        },
    }


def _compact(text: str | None, limit: int) -> str:
    value = re.sub(r"\s+", " ", (text or "").strip())
    if len(value) <= limit:
        return value
    return value[: max(1, limit - 1)].rstrip() + "…"


def _chapter_query_text(session: Session, project_id: str, chapter: Chapter | None) -> str:
    if chapter is None:
        return ""
    parts = [
        chapter.title or "",
        chapter.summary or "",
        chapter.recap or "",
        (chapter.blueprint_json or "")[:4000],
    ]
    previous_chapter = session.exec(
        select(Chapter)
        .where(
            Chapter.project_id == project_id,
            Chapter.chapter_no < chapter.chapter_no,
        )
        .order_by(Chapter.chapter_no.desc())
    ).first()
    if previous_chapter is not None:
        parts.extend(
            [
                previous_chapter.title or "",
                previous_chapter.summary or "",
                previous_chapter.recap or "",
            ]
        )
    return "\n".join(part for part in parts if part)


def _entry_score(entry: SettingEntry, query_text: str, tags: list[str]) -> float:
    score = 0.0
    if entry.category == "world":
        score += 5.0
    elif entry.category == "character":
        score += 2.5
        if any(word in (entry.role or "") for word in ("主角", "反派", "核心", "男主", "女主")):
            score += 1.5
    else:
        score += 1.0
    if entry.name and entry.name in query_text:
        score += 8.0
    if any(tag and tag in query_text for tag in tags):
        score += 2.0
    if entry.status in {"active", "unknown"}:
        score += 0.5
    return score


def build_settings_context(
    session: Session,
    project_id: str,
    chapter: Chapter | None = None,
    *,
    max_chars: int = 2400,
) -> str:
    """按相关性和预算生成注入正文/蓝图/审稿的设定资料上下文。"""
    max_chars = max(300, int(max_chars))
    entries = [
        entry
        for entry in list_project_entries(session, project_id)
        if (entry.name or "").strip() and entry.status != "archived"
    ]
    if not entries:
        return ""

    query_text = _chapter_query_text(session, project_id, chapter)
    entry_map = {entry.id: entry for entry in entries}
    states_by_entry = character_state_service.build_states_by_entry(session, project_id)
    target_chapter_no = chapter.chapter_no if chapter is not None else None

    scored = []
    for entry in entries:
        tags = parse_tags(entry.tags_json)
        scored.append((_entry_score(entry, query_text, tags), entry, tags))
    scored.sort(
        key=lambda item: (
            -item[0],
            CATEGORY_ORDER.index(item[1].category)
            if item[1].category in CATEGORY_ORDER
            else 99,
            item[1].created_at.isoformat() if item[1].created_at else "",
        )
    )

    selected_ids: set[str] = set()
    grouped: dict[str, list[str]] = {category: [] for category in CATEGORY_ORDER}
    used = 0

    for _score, entry, tags in scored:
        category_label = CATEGORY_LABELS.get(entry.category, entry.category)
        status_text = status_label(entry.category, entry.status)
        role_text = f" · {entry.role.strip()}" if entry.role and entry.role.strip() else ""
        tag_text = f"；标签：{'、'.join(tags[:5])}" if tags else ""
        chapter_range = ""
        if entry.first_chapter_no:
            chapter_range = f"；首次第 {entry.first_chapter_no} 章"
            if entry.last_chapter_no and entry.last_chapter_no != entry.first_chapter_no:
                chapter_range += f"，退场第 {entry.last_chapter_no} 章"
        body_parts = []
        if entry.summary:
            body_parts.append(_compact(entry.summary, 180))
        if entry.details:
            body_parts.append(_compact(entry.details, 220))
        body = "；".join(part for part in body_parts if part) or "（暂无补充说明）"
        state_note = ""
        if entry.category == "character":
            state_note = character_state_service.build_entry_state_context(
                states_by_entry.get(entry.id, []), target_chapter_no
            )
        state_suffix = f"；{state_note}" if state_note else ""
        line = f"- [{category_label}] {entry.name}（{status_text}{role_text}{tag_text}{chapter_range}{state_suffix}）：{body}"
        if used + len(line) + 1 > max_chars:
            continue
        grouped.setdefault(entry.category, []).append(line)
        selected_ids.add(entry.id)
        used += len(line) + 1

    # 如果预算极紧，至少保留一条最相关设定，避免上下文完全丢失。
    if not selected_ids and scored:
        _score, entry, tags = scored[0]
        category_label = CATEGORY_LABELS.get(entry.category, entry.category)
        fallback = f"- [{category_label}] {entry.name}：{_compact(entry.summary or entry.details or '（暂无说明）', 120)}"
        grouped.setdefault(entry.category, []).append(fallback[: max(60, max_chars - 40)])
        selected_ids.add(entry.id)
        used += len(fallback)

    if not selected_ids:
        return ""

    relations = list_project_relationships(session, project_id)
    relation_lines: list[str] = []
    for relationship in relations:
        if relationship.status == "broken":
            continue
        source = entry_map.get(relationship.source_id)
        target = entry_map.get(relationship.target_id)
        if source is None or target is None:
            continue
        if relationship.source_id not in selected_ids and relationship.target_id not in selected_ids:
            continue
        status_text = RELATION_STATUS_LABELS.get(relationship.status, relationship.status)
        description = f"：{_compact(relationship.description, 90)}" if relationship.description else ""
        line = (
            f"- {source.name} —[{relationship.relation_type}]→ {target.name}"
            f"（{status_text}）{description}"
        )
        if used + len(line) + 1 > max_chars:
            continue
        relation_lines.append(line)
        used += len(line) + 1
        if len(relation_lines) >= 16:
            break

    sections: list[str] = ["【设定资料库（必须遵守，不得改写已有设定）】"]
    for category in CATEGORY_ORDER:
        lines = grouped.get(category) or []
        if not lines:
            continue
        sections.append(f"{CATEGORY_LABELS.get(category, category)}：")
        sections.extend(lines)
    if relation_lines:
        sections.append("人物关系：")
        sections.extend(relation_lines)

    text = "\n".join(sections).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text


def build_context_preview(
    session: Session,
    project_id: str,
    chapter: Chapter | None = None,
    *,
    max_chars: int = 2400,
) -> dict[str, Any]:
    payload = build_library_payload(session, project_id)
    text = build_settings_context(session, project_id, chapter, max_chars=max_chars)
    included_categories = {
        label: text.count(f"[{label}]")
        for label in CATEGORY_LABELS.values()
        if f"[{label}]" in text
    }
    return {
        "text": text,
        "char_count": len(text),
        "max_chars": max_chars,
        "entry_count": sum(included_categories.values()),
        "library_entry_count": payload["counts"]["total"],
        "relationship_count": text.count("—["),
        "character_state_count": text.count("随章状态：") + text.count("章仅标记为回忆/提及"),
        "included_categories": included_categories,
        "truncated": len(text) >= max_chars - 1,
    }