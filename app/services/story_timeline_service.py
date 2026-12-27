from __future__ import annotations

import json
from typing import Any

from sqlmodel import Session, select

from app.models import (
    Chapter,
    CharacterStateEvent,
    FactEvent,
    SettingEntry,
    SettingRelationship,
)
from app.services import character_state_service, setting_service

TIMELINE_TYPES = {"all", "character", "foreshadow", "relationship"}
FORESHADOW_OPERATION_LABELS = {
    "foreshadow_plant": "埋设",
    "foreshadow_advance": "推进",
    "foreshadow_recover": "回收",
}


def _safe_json(value: str | None) -> dict[str, Any]:
    try:
        data = json.loads(value or "{}")
    except (json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _chapter_maps(
    session: Session, project_id: str
) -> tuple[dict[str, int], dict[int, str]]:
    chapters = session.exec(
        select(Chapter).where(Chapter.project_id == project_id)
    ).all()
    id_to_no = {item.id: item.chapter_no for item in chapters}
    no_to_title = {item.chapter_no: (item.title or "未命名") for item in chapters}
    return id_to_no, no_to_title


def _relationship_anchor_chapter(
    source: SettingEntry | None,
    target: SettingEntry | None,
) -> tuple[int | None, str]:
    """把关系锚定到双方首次共同登场的章节（取较晚的首次登场章）。"""
    starts = [
        item.first_chapter_no
        for item in (source, target)
        if item is not None and item.first_chapter_no is not None
    ]
    if starts:
        return max(starts), "setting_first_appearance"
    return None, "unbound"


def build_story_timeline(
    session: Session,
    project_id: str,
    *,
    event_type: str = "all",
    query: str = "",
    chapter_from: int | None = None,
    chapter_to: int | None = None,
    include_proposed: bool = False,
    offset: int = 0,
    limit: int = 200,
) -> dict[str, Any]:
    """统一角色状态、伏笔生命周期与人物关系的故事时间线。"""
    event_type = event_type if event_type in TIMELINE_TYPES else "all"
    keyword = (query or "").strip().lower()
    offset = max(0, int(offset or 0))
    limit = max(1, min(500, int(limit or 200)))
    chapter_ids, chapter_titles = _chapter_maps(session, project_id)

    entries = list(
        session.exec(
            select(SettingEntry).where(SettingEntry.project_id == project_id)
        ).all()
    )
    entry_map = {entry.id: entry for entry in entries}
    items: list[dict[str, Any]] = []

    # 1. 角色随章状态
    state_events = list(
        session.exec(
            select(CharacterStateEvent)
            .where(CharacterStateEvent.project_id == project_id)
            .order_by(
                CharacterStateEvent.chapter_no.asc(),
                CharacterStateEvent.created_at.asc(),
            )
        ).all()
    )
    for state in state_events:
        entry = entry_map.get(state.entry_id)
        name = entry.name if entry else "未知角色"
        summary_parts = [f"{name}：{character_state_service.state_label(state.status)}"]
        if entry and entry.role:
            summary_parts.append(f"身份：{entry.role}")
        if state.location:
            summary_parts.append(f"地点：{state.location}")
        if state.summary:
            summary_parts.append(state.summary)
        items.append(
            {
                "id": f"character:{state.id}",
                "type": "character",
                "type_label": "角色状态",
                "event_kind": "character_state",
                "event_label": character_state_service.state_label(state.status),
                "subtype": state.status,
                "title": f"{name} · {character_state_service.state_label(state.status)}",
                "entity_name": name,
                "entity_id": state.entry_id,
                "chapter_id": state.chapter_id,
                "chapter_no": state.chapter_no,
                "chapter_title": chapter_titles.get(state.chapter_no),
                "chapter_basis": "explicit",
                "content": "；".join(summary_parts),
                "summary": state.summary or "",
                "location": state.location or "",
                "severity": "warning" if state.status == "dead" else "info",
                "created_at": state.created_at.isoformat() if state.created_at else None,
                "source_id": state.id,
            }
        )

    # 2. 伏笔事件
    statement = select(FactEvent).where(FactEvent.project_id == project_id)
    if include_proposed:
        statement = statement.where(FactEvent.status.in_(["confirmed", "proposed"]))
    else:
        statement = statement.where(FactEvent.status == "confirmed")
    facts = list(session.exec(statement.order_by(FactEvent.created_at.asc())).all())
    for fact in facts:
        if not fact.event_type.startswith("foreshadow_"):
            continue
        payload = _safe_json(fact.payload_json)
        operation = {
            "foreshadow_plant": "plant",
            "foreshadow_advance": "advance",
            "foreshadow_recover": "recover",
        }.get(fact.event_type, str(payload.get("operation") or "plant"))
        operation_label = {
            "plant": "埋设",
            "advance": "推进",
            "recover": "回收",
        }.get(operation, operation)
        foreshadow_title = (
            payload.get("foreshadow_title")
            or fact.entity_name
            or (fact.content or "")[:40]
            or "未命名伏笔"
        )
        chapter_no = (
            chapter_ids.get(fact.chapter_id)
            if fact.chapter_id
            else payload.get("chapter_no")
        )
        chapter_no = int(chapter_no) if chapter_no is not None else None
        items.append(
            {
                "id": f"foreshadow:{fact.id}",
                "type": "foreshadow",
                "type_label": "伏笔",
                "event_kind": fact.event_type,
                "event_label": operation_label,
                "subtype": operation,
                "title": f"伏笔「{foreshadow_title}」· {operation_label}",
                "entity_name": str(foreshadow_title),
                "entity_id": str(payload.get("foreshadow_key") or foreshadow_title),
                "chapter_id": fact.chapter_id,
                "chapter_no": chapter_no,
                "chapter_title": chapter_titles.get(chapter_no) if chapter_no else None,
                "chapter_basis": "explicit" if chapter_no is not None else "unbound",
                "content": fact.content or "",
                "summary": fact.content or "",
                "severity": "warning" if operation == "recover" else "info",
                "created_at": fact.created_at.isoformat() if fact.created_at else None,
                "source_id": fact.id,
                "fact_status": fact.status,
            }
        )

    # 3. 设定关系（以双方首次共同登场章节为锚点）
    relationships = list(
        session.exec(
            select(SettingRelationship)
            .where(SettingRelationship.project_id == project_id)
            .order_by(SettingRelationship.created_at.asc())
        ).all()
    )
    for relation in relationships:
        source = entry_map.get(relation.source_id)
        target = entry_map.get(relation.target_id)
        source_name = source.name if source else "未知条目"
        target_name = target.name if target else "未知条目"
        anchor_chapter, basis = _relationship_anchor_chapter(source, target)
        status_label = setting_service.RELATION_STATUS_LABELS.get(
            relation.status, relation.status or "正常"
        )
        content_bits = [f"{source_name} — {relation.relation_type} → {target_name}"]
        if relation.description:
            content_bits.append(relation.description)
        content_bits.append(f"状态：{status_label}")
        if basis == "setting_first_appearance":
            content_bits.append(f"按双方设定首次登场章节定位到第 {anchor_chapter} 章")
        else:
            content_bits.append("双方设定未填写首次登场章节")
        items.append(
            {
                "id": f"relationship:{relation.id}",
                "type": "relationship",
                "type_label": "关系",
                "event_kind": "setting_relationship",
                "event_label": status_label,
                "subtype": relation.status or "active",
                "title": f"{source_name} {relation.relation_type} {target_name}",
                "entity_name": f"{source_name}/{target_name}",
                "entity_id": relation.id,
                "chapter_id": None,
                "chapter_no": anchor_chapter,
                "chapter_title": chapter_titles.get(anchor_chapter) if anchor_chapter else None,
                "chapter_basis": basis,
                "content": "；".join(content_bits),
                "summary": relation.description or "",
                "relation_type": relation.relation_type,
                "relation_status": relation.status,
                "source_name": source_name,
                "target_name": target_name,
                "severity": "warning" if relation.status == "broken" else "info",
                "created_at": relation.created_at.isoformat()
                if relation.created_at
                else None,
                "source_id": relation.id,
            }
        )

    # 类型 / 关键字 / 章节范围筛选
    filtered: list[dict[str, Any]] = []
    for item in items:
        if event_type != "all" and item["type"] != event_type:
            continue
        if chapter_from is not None:
            if item.get("chapter_no") is None or int(item["chapter_no"]) < chapter_from:
                continue
        if chapter_to is not None:
            if item.get("chapter_no") is None or int(item["chapter_no"]) > chapter_to:
                continue
        if keyword:
            haystack = " ".join(
                str(item.get(key) or "")
                for key in (
                    "title",
                    "entity_name",
                    "content",
                    "summary",
                    "event_label",
                    "chapter_title",
                    "relation_type",
                )
            ).lower()
            if keyword not in haystack:
                continue
        filtered.append(item)

    filtered.sort(
        key=lambda item: (
            item.get("chapter_no") is None,
            item.get("chapter_no") if item.get("chapter_no") is not None else 10**9,
            item.get("created_at") or "",
            item.get("id") or "",
        )
    )
    total = len(filtered)
    page_items = filtered[offset : offset + limit]

    type_counts = {"character": 0, "foreshadow": 0, "relationship": 0}
    chapter_numbers: set[int] = set()
    unbound_count = 0
    for item in filtered:
        type_counts[item["type"]] = type_counts.get(item["type"], 0) + 1
        if item.get("chapter_no") is None:
            unbound_count += 1
        else:
            chapter_numbers.add(int(item["chapter_no"]))

    return {
        "items": page_items,
        "total": total,
        "offset": offset,
        "limit": limit,
        "filters": {
            "type": event_type,
            "query": query.strip(),
            "chapter_from": chapter_from,
            "chapter_to": chapter_to,
            "include_proposed": include_proposed,
        },
        "stats": {
            "total": total,
            "character": type_counts["character"],
            "foreshadow": type_counts["foreshadow"],
            "relationship": type_counts["relationship"],
            "chapter_count": len(chapter_numbers),
            "unbound_count": unbound_count,
            "warning_count": sum(1 for item in filtered if item.get("severity") == "warning"),
        },
    }