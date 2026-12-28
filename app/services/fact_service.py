from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import func
from sqlmodel import Session, desc, select

from app.models import (
    Chapter,
    ChapterVersion,
    FactEvent,
    MaterialItem,
    Outline,
    Project,
    SettingEntry,
    SettingRelationship,
    VolumeGoal,
)
from app.services import setting_service
from app.services.knowledge_service import (
    KNOWLEDGE_EVENT_TYPE,
    normalize_knowledge_state,
)
from app.services.review_service import get_latest_content_version

FACT_TYPES = {"fact", "state_change", "knowledge"}
FORESHADOW_OPERATIONS = {
    "plant": "foreshadow_plant",
    "advance": "foreshadow_advance",
    "recover": "foreshadow_recover",
}
ENTITY_TYPES = {
    "character",
    "location",
    "item",
    "relationship",
    "goal",
    "power",
    "world",
    "threat",
    "other",
}
FACT_STATUSES = {"proposed", "confirmed", "rejected", "archived"}


def fact_to_dict(fact: FactEvent) -> dict[str, Any]:
    try:
        payload = json.loads(fact.payload_json or "{}")
    except json.JSONDecodeError:
        payload = {}

    return {
        "id": fact.id,
        "project_id": fact.project_id,
        "chapter_id": fact.chapter_id,
        "chapter_version_id": fact.chapter_version_id,
        "event_type": fact.event_type,
        "entity_type": fact.entity_type,
        "entity_name": fact.entity_name,
        "content": fact.content,
        "payload": payload if isinstance(payload, dict) else {},
        "source": fact.source,
        "status": fact.status,
        "confidence": fact.confidence,
        "created_at": fact.created_at,
        "confirmed_at": fact.confirmed_at,
    }


def normalize_events(raw_events: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_events, list):
        return []

    result: list[dict[str, Any]] = []
    for item in raw_events:
        if not isinstance(item, dict):
            continue

        content = str(item.get("content") or "").strip()
        if not content:
            continue

        raw_type = str(item.get("event_type") or "fact").strip().lower()
        operation = str(item.get("operation") or "").strip().lower()

        if raw_type == "foreshadow" or raw_type.startswith("foreshadow"):
            if raw_type in FORESHADOW_OPERATIONS.values():
                event_type = raw_type
            else:
                event_type = FORESHADOW_OPERATIONS.get(operation, "foreshadow_plant")
        elif raw_type == "state_change":
            event_type = "state_change"
        elif raw_type in {"knowledge", "knowledge_state", "knowledge_change"}:
            event_type = KNOWLEDGE_EVENT_TYPE
        else:
            event_type = "fact"

        entity_type = str(item.get("entity_type") or "other").strip().lower()
        if entity_type not in ENTITY_TYPES:
            entity_type = "other"

        try:
            confidence = float(item.get("confidence")) if item.get("confidence") is not None else None
        except (TypeError, ValueError):
            confidence = None
        if confidence is not None:
            confidence = max(0.0, min(1.0, confidence))

        foreshadow_key = str(item.get("foreshadow_key") or "").strip()[:100] or None
        foreshadow_title = str(item.get("foreshadow_title") or "").strip()[:200] or None
        payload: dict[str, Any] = {
            "operation": operation or None,
            "foreshadow_key": foreshadow_key,
            "foreshadow_title": foreshadow_title,
        }
        if event_type == KNOWLEDGE_EVENT_TYPE:
            knowledge_title = str(
                item.get("knowledge_title")
                or item.get("title")
                or item.get("knowledge_content")
                or content
            ).strip()[:200]
            knowledge_key = str(
                item.get("knowledge_key") or knowledge_title
            ).strip()[:120]
            knowledge_state = normalize_knowledge_state(
                item.get("knowledge_state") or item.get("state")
            )
            payload.update(
                {
                    "knowledge_key": knowledge_key or None,
                    "knowledge_title": knowledge_title or None,
                    "knowledge_state": knowledge_state,
                }
            )
            if entity_type == "other":
                entity_type = "character"

        result.append(
            {
                "event_type": event_type,
                "entity_type": entity_type,
                "entity_name": str(item.get("entity_name") or "").strip()[:100] or None,
                "content": content[:2000],
                "confidence": confidence,
                "payload": payload,
            }
        )

    return result


def replace_proposed_for_version(
    session: Session,
    chapter_version_id: str,
) -> None:
    old_events = session.exec(
        select(FactEvent).where(
            FactEvent.chapter_version_id == chapter_version_id,
            FactEvent.source == "ai",
            FactEvent.status == "proposed",
        )
    ).all()
    for event in old_events:
        session.delete(event)


def _identity_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _event_identity(
    event_type: str,
    entity_name: str | None,
    content: str,
    foreshadow_key: str | None = None,
) -> tuple[str, str, str, str]:
    return (
        _identity_text(event_type),
        _identity_text(entity_name),
        _identity_text(content),
        _identity_text(foreshadow_key),
    )


def _fact_identity(fact: FactEvent) -> tuple[str, str, str, str]:
    try:
        payload = json.loads(fact.payload_json or "{}")
    except json.JSONDecodeError:
        payload = {}
    foreshadow_key = payload.get("foreshadow_key") if isinstance(payload, dict) else None
    return _event_identity(
        fact.event_type,
        fact.entity_name,
        fact.content,
        foreshadow_key,
    )


def dedupe_events_for_chapter(
    session: Session,
    chapter_id: str,
    events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """跳过与本章已有事实完全同文的抽取结果，避免忽略/确认后重复复活。"""
    existing_facts = session.exec(
        select(FactEvent).where(FactEvent.chapter_id == chapter_id)
    ).all()
    seen = {_fact_identity(fact) for fact in existing_facts}

    unique_events: list[dict[str, Any]] = []
    for item in events:
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        identity = _event_identity(
            str(item.get("event_type") or ""),
            item.get("entity_name"),
            str(item.get("content") or ""),
            payload.get("foreshadow_key"),
        )
        if identity in seen:
            continue
        seen.add(identity)
        unique_events.append(item)
    return unique_events


def create_facts(
    session: Session,
    *,
    project_id: str,
    chapter_id: str,
    chapter_version_id: str | None,
    events: list[dict[str, Any]],
) -> list[FactEvent]:
    if chapter_version_id:
        replace_proposed_for_version(session, chapter_version_id)
        session.flush()

    events = dedupe_events_for_chapter(session, chapter_id, events)

    facts: list[FactEvent] = []
    for item in events:
        fact = FactEvent(
            project_id=project_id,
            chapter_id=chapter_id,
            chapter_version_id=chapter_version_id,
            event_type=item["event_type"],
            entity_type=item["entity_type"],
            entity_name=item["entity_name"],
            content=item["content"],
            payload_json=json.dumps(item.get("payload") or {}, ensure_ascii=False),
            source="ai",
            status="proposed",
            confidence=item.get("confidence"),
        )
        session.add(fact)
        facts.append(fact)

    session.commit()
    for fact in facts:
        session.refresh(fact)
    return facts


def set_fact_status(
    session: Session,
    fact: FactEvent,
    status: str,
) -> FactEvent:
    if status not in FACT_STATUSES:
        raise ValueError("无效的事实状态")

    fact.status = status
    fact.confirmed_at = datetime.now(timezone.utc) if status == "confirmed" else None
    session.add(fact)
    session.commit()
    session.refresh(fact)
    return fact


def normalize_manual_event(data: dict[str, Any]) -> dict[str, Any]:
    event_type = str(data.get("event_type") or "fact").strip().lower()
    if event_type.startswith("foreshadow_"):
        normalized = normalize_events(
            [
                {
                    "event_type": event_type,
                    "entity_type": data.get("entity_type") or "other",
                    "entity_name": data.get("entity_name"),
                    "content": data.get("content"),
                    "foreshadow_key": data.get("foreshadow_key"),
                    "foreshadow_title": data.get("foreshadow_title"),
                }
            ]
        )
    else:
        normalized = normalize_events(
            [
                {
                    "event_type": event_type,
                    "entity_type": data.get("entity_type") or "other",
                    "entity_name": data.get("entity_name") or data.get("knower"),
                    "content": data.get("content"),
                    "knowledge_key": data.get("knowledge_key"),
                    "knowledge_title": data.get("knowledge_title") or data.get("title"),
                    "knowledge_state": data.get("knowledge_state") or data.get("state"),
                }
            ]
        )

    if not normalized:
        raise ValueError("事实内容不能为空")

    item = normalized[0]
    if item["event_type"].startswith("foreshadow_"):
        payload = item.setdefault("payload", {})
        if not payload.get("foreshadow_title"):
            payload["foreshadow_title"] = item.get("entity_name") or item["content"][:40]
    return item


def create_manual_fact(
    session: Session,
    *,
    project_id: str,
    chapter_id: str | None,
    data: dict[str, Any],
) -> FactEvent:
    item = normalize_manual_event(data)
    fact = FactEvent(
        project_id=project_id,
        chapter_id=chapter_id,
        chapter_version_id=None,
        event_type=item["event_type"],
        entity_type=item["entity_type"],
        entity_name=item["entity_name"],
        content=item["content"],
        payload_json=json.dumps(item.get("payload") or {}, ensure_ascii=False),
        source="manual",
        status="confirmed",
        confidence=1.0,
        confirmed_at=datetime.now(timezone.utc),
    )
    session.add(fact)
    session.commit()
    session.refresh(fact)
    return fact


def update_manual_fact(
    session: Session,
    fact: FactEvent,
    data: dict[str, Any],
) -> FactEvent:
    current = fact_to_dict(fact)
    merged = {
        "event_type": data.get("event_type", current["event_type"]),
        "entity_type": data.get("entity_type", current.get("entity_type") or "other"),
        "entity_name": data.get("entity_name", current.get("entity_name")),
        "content": data.get("content", current["content"]),
        "foreshadow_key": current.get("payload", {}).get("foreshadow_key"),
        "foreshadow_title": current.get("payload", {}).get("foreshadow_title"),
        "knowledge_key": current.get("payload", {}).get("knowledge_key"),
        "knowledge_title": current.get("payload", {}).get("knowledge_title"),
        "knowledge_state": current.get("payload", {}).get("knowledge_state"),
    }

    if data.get("foreshadow_title") is not None:
        merged["foreshadow_title"] = data["foreshadow_title"]
    for key in ("knowledge_key", "knowledge_title", "knowledge_state"):
        if data.get(key) is not None:
            merged[key] = data[key]

    item = normalize_manual_event(merged)
    payload = item.get("payload") or {}

    # 保留已有伏笔稳定键，避免编辑标题后同一伏笔被拆成两组。
    old_payload = current.get("payload") or {}
    if old_payload.get("foreshadow_key") and not payload.get("foreshadow_key"):
        payload["foreshadow_key"] = old_payload["foreshadow_key"]

    fact.event_type = item["event_type"]
    fact.entity_type = item["entity_type"]
    fact.entity_name = item["entity_name"]
    fact.content = item["content"]
    fact.payload_json = json.dumps(payload, ensure_ascii=False)

    status = data.get("status")
    if status is not None:
        if status not in FACT_STATUSES:
            raise ValueError("无效的事实状态")
        fact.status = status
        fact.confirmed_at = datetime.now(timezone.utc) if status == "confirmed" else None
    elif fact.source == "manual" and fact.status == "rejected":
        # 人工修改已忽略条目时，默认重新确认，避免“改完仍不进上下文”的困惑。
        fact.status = "confirmed"
        fact.confirmed_at = datetime.now(timezone.utc)

    session.add(fact)
    session.commit()
    session.refresh(fact)
    return fact


def _compact_inline_text(text: str | None, limit: int) -> str:
    normalized = re.sub(r"\s+", " ", text or "").strip()
    if len(normalized) <= limit:
        return normalized
    return normalized[: max(0, limit - 1)].rstrip() + "…"


def _get_previous_chapter(session: Session, chapter: Chapter) -> Chapter | None:
    return session.exec(
        select(Chapter)
        .where(
            Chapter.project_id == chapter.project_id,
            Chapter.chapter_no < chapter.chapter_no,
        )
        .order_by(desc(Chapter.chapter_no))
    ).first()


def _previous_chapter_tail(
    session: Session,
    chapter: Chapter,
    tail_chars: int = 700,
    recap_chars: int = 500,
    previous: Chapter | None = None,
) -> str | None:
    previous = previous if previous is not None else _get_previous_chapter(session, chapter)
    if previous is None:
        return None

    parts: list[str] = []
    recap = _compact_inline_text(previous.recap, recap_chars)
    if recap:
        parts.append(f"章节回顾：{recap}")

    version = get_latest_content_version(session, previous.id)
    if version is not None and version.content_md:
        raw_text = re.sub(r"\s+", " ", version.content_md).strip()
        if raw_text:
            text = raw_text
            if len(text) > tail_chars:
                text = "……" + text[-tail_chars:]
            parts.append(f"结尾：{text}")

    if not parts:
        return None

    heading = f"第 {previous.chapter_no} 章《{previous.title or '未命名'}》"
    return heading + "\n" + "\n".join(parts)


def _recent_recap_context(
    session: Session,
    chapter: Chapter,
    *,
    excluded_chapter_id: str | None = None,
    max_chars: int = 700,
    chapter_limit: int = 3,
) -> tuple[str | None, int]:
    """返回紧邻上一章之前的数章回顾，按由早到晚排列并控制预算。"""
    rows = session.exec(
        select(Chapter)
        .where(
            Chapter.project_id == chapter.project_id,
            Chapter.chapter_no < chapter.chapter_no,
        )
        .order_by(desc(Chapter.chapter_no))
        .limit(chapter_limit + 2)
    ).all()

    lines: list[str] = []
    used_chars = 0
    for item in rows:
        if item.id == excluded_chapter_id:
            continue

        recap = _compact_inline_text(item.recap, 240)
        if not recap:
            continue

        line = (
            f"- 第 {item.chapter_no} 章"
            f"《{item.title or '未命名'}》回顾：{recap}"
        )
        additional_chars = len(line) + 1
        if lines and used_chars + additional_chars > max_chars:
            break

        lines.append(line)
        used_chars += additional_chars
        if len(lines) >= chapter_limit:
            break

    if not lines:
        return None, 0

    lines.reverse()
    return "更早章节回顾：\n" + "\n".join(lines), len(lines)


def _chapter_number_map(session: Session, project_id: str) -> dict[str, tuple[int, str | None]]:
    rows = session.exec(
        select(Chapter.id, Chapter.chapter_no, Chapter.title).where(
            Chapter.project_id == project_id
        )
    ).all()
    return {chapter_id: (chapter_no, title) for chapter_id, chapter_no, title in rows}


def _foreshadow_group_key(fact: FactEvent, payload: dict[str, Any]) -> str:
    group_key = payload.get("foreshadow_group")
    if group_key:
        return str(group_key)

    explicit_key = payload.get("foreshadow_key")
    if explicit_key:
        return f"key:{explicit_key}"

    if fact.entity_name:
        return f"entity:{fact.entity_type or 'other'}:{fact.entity_name}"

    normalized = re.sub(r"\s+", "", fact.content)[:24]
    return f"content:{normalized}"


def build_continuity_overview(
    session: Session,
    project_id: str,
    *,
    current_chapter_no: int | None = None,
    stale_chapter_gap: int = 8,
    timeline_limit: int = 50,
    foreshadow_limit: int = 50,
) -> dict[str, Any]:
    """把已确认事件归约为实体状态卡和伏笔生命周期。"""
    chapter_map = _chapter_number_map(session, project_id)

    def chapter_no_of(fact: FactEvent) -> int | None:
        if not fact.chapter_id:
            return None
        mapped = chapter_map.get(fact.chapter_id)
        return mapped[0] if mapped else None

    facts = session.exec(
        select(FactEvent)
        .where(
            FactEvent.project_id == project_id,
            FactEvent.status == "confirmed",
        )
        .order_by(FactEvent.created_at.asc())
    ).all()

    entity_groups: dict[tuple[str, str], dict[str, Any]] = {}
    foreshadow_groups: dict[str, dict[str, Any]] = {}
    timeline_items: list[dict[str, Any]] = []
    fact_chapter_numbers: list[int] = []

    for fact in facts:
        chapter_no = chapter_no_of(fact)
        chapter_title = None
        if fact.chapter_id and fact.chapter_id in chapter_map:
            chapter_title = chapter_map[fact.chapter_id][1]
        if chapter_no is not None:
            fact_chapter_numbers.append(chapter_no)

        fact_dict = fact_to_dict(fact)
        timeline_items.append(
            {
                "id": fact.id,
                "chapter_id": fact.chapter_id,
                "chapter_no": chapter_no,
                "chapter_title": chapter_title,
                "event_type": fact.event_type,
                "entity_type": fact.entity_type,
                "entity_name": fact.entity_name,
                "content": fact.content,
                "payload": fact_dict.get("payload") or {},
                "created_at": fact_dict.get("created_at"),
            }
        )

        if fact.event_type in {"fact", "state_change"}:
            entity_type = fact.entity_type or "other"
            entity_name = fact.entity_name or "未命名实体"
            key = (entity_type, entity_name)
            group = entity_groups.setdefault(
                key,
                {
                    "entity_type": entity_type,
                    "entity_name": entity_name,
                    "mention_count": 0,
                    "first_chapter_no": chapter_no,
                    "last_chapter_no": chapter_no,
                    "static_facts": [],
                    "state_changes": [],
                    "current_state": None,
                },
            )

            group["mention_count"] += 1
            if chapter_no is not None:
                if group["first_chapter_no"] is None or chapter_no < group["first_chapter_no"]:
                    group["first_chapter_no"] = chapter_no
                if group["last_chapter_no"] is None or chapter_no > group["last_chapter_no"]:
                    group["last_chapter_no"] = chapter_no

            item = {
                "content": fact.content,
                "chapter_no": chapter_no,
                "event_id": fact.id,
            }
            if fact.event_type == "state_change":
                group["state_changes"].append(item)
                group["current_state"] = fact.content
            else:
                group["static_facts"].append(item)

        elif fact.event_type.startswith("foreshadow_"):
            payload = fact_dict["payload"]
            group_key = _foreshadow_group_key(fact, payload)
            operation = {
                "foreshadow_plant": "plant",
                "foreshadow_advance": "advance",
                "foreshadow_recover": "recover",
            }.get(fact.event_type, payload.get("operation") or "plant")

            group = foreshadow_groups.setdefault(
                group_key,
                {
                    "key": group_key,
                    "title": payload.get("foreshadow_title") or fact.entity_name or fact.content[:40],
                    "status": "open",
                    "planted_chapter_no": None,
                    "planted_chapter_title": None,
                    "latest_chapter_no": None,
                    "latest_chapter_title": None,
                    "plant_content": None,
                    "latest_content": fact.content,
                    "event_count": 0,
                    "events": [],
                },
            )

            group["event_count"] += 1
            group["latest_content"] = fact.content
            if payload.get("foreshadow_title"):
                group["title"] = payload["foreshadow_title"]

            if chapter_no is not None:
                if group["latest_chapter_no"] is None or chapter_no > group["latest_chapter_no"]:
                    group["latest_chapter_no"] = chapter_no
                    group["latest_chapter_title"] = chapter_title
                if operation == "plant" and (
                    group["planted_chapter_no"] is None
                    or chapter_no < group["planted_chapter_no"]
                ):
                    group["planted_chapter_no"] = chapter_no
                    group["planted_chapter_title"] = chapter_title
                    group["plant_content"] = fact.content

            operation_label = {
                "plant": "埋设",
                "advance": "推进",
                "recover": "回收",
            }.get(operation, operation)
            group["events"].append(
                {
                    "fact_id": fact.id,
                    "chapter_id": fact.chapter_id,
                    "chapter_no": chapter_no,
                    "chapter_title": chapter_title,
                    "operation": operation,
                    "operation_label": operation_label,
                    "content": fact.content,
                    "created_at": fact_dict.get("created_at"),
                    "confirmed_at": fact_dict.get("confirmed_at"),
                }
            )

            if operation == "recover":
                group["status"] = "recovered"
            elif operation == "advance" and group["status"] != "recovered":
                group["status"] = "advanced"
            elif operation == "plant" and group["status"] not in {"advanced", "recovered"}:
                group["status"] = "open"

    if current_chapter_no is not None:
        progress_chapter_no = current_chapter_no - 1
    else:
        written_chapter_nos = session.exec(
            select(Chapter.chapter_no).where(
                Chapter.project_id == project_id,
                Chapter.word_count > 0,
            )
        ).all()
        progress_chapter_no = max(
            [*written_chapter_nos, *fact_chapter_numbers],
            default=0,
        )

    entities: list[dict[str, Any]] = []
    for group in entity_groups.values():
        group["static_facts"] = list(reversed(group["static_facts"][-5:]))
        group["state_changes"] = list(reversed(group["state_changes"][-5:]))
        entities.append(group)
    entities.sort(
        key=lambda item: (item["last_chapter_no"] or 0, item["mention_count"]),
        reverse=True,
    )

    foreshadows: list[dict[str, Any]] = []
    stale_count = 0
    for group in foreshadow_groups.values():
        group["events"].sort(
            key=lambda event: (
                event.get("chapter_no") is None,
                event.get("chapter_no") or 0,
                event.get("created_at") or "",
            )
        )
        if group["events"]:
            latest_event = group["events"][-1]
            group["latest_content"] = latest_event.get("content") or group["latest_content"]
            if latest_event.get("chapter_no") is not None:
                group["latest_chapter_no"] = latest_event.get("chapter_no")
                group["latest_chapter_title"] = latest_event.get("chapter_title")
        planted = group["planted_chapter_no"]
        latest = group["latest_chapter_no"] or planted
        gap = None
        needs_reminder = False
        reminder_reason = None

        if planted is not None and group["status"] != "recovered":
            reference = progress_chapter_no or latest or planted
            gap = max(0, reference - (latest or planted))
            if group["status"] == "open" and gap >= stale_chapter_gap:
                needs_reminder = True
                reminder_reason = f"已埋设约 {gap} 章未推进"
            elif group["status"] == "advanced" and gap >= stale_chapter_gap:
                needs_reminder = True
                reminder_reason = f"最近推进后约 {gap} 章未回收"

        group["chapter_gap"] = gap
        group["needs_reminder"] = needs_reminder
        group["reminder_reason"] = reminder_reason
        if needs_reminder:
            stale_count += 1
        foreshadows.append(group)

    foreshadows.sort(
        key=lambda item: (
            item["status"] == "recovered",
            0 if item["needs_reminder"] else 1,
            -(item["latest_chapter_no"] or 0),
        )
    )

    open_count = sum(item["status"] != "recovered" for item in foreshadows)
    safe_timeline_limit = max(1, min(int(timeline_limit or 50), 2000))
    safe_foreshadow_limit = max(1, min(int(foreshadow_limit or 50), 2000))
    timeline = list(reversed(timeline_items[-safe_timeline_limit:]))

    return {
        "progress_chapter_no": progress_chapter_no,
        "entity_count": len(entities),
        "foreshadow_count": len(foreshadows),
        "open_foreshadow_count": open_count,
        "stale_foreshadow_count": stale_count,
        "entities": entities[:30],
        "foreshadows": foreshadows[:safe_foreshadow_limit],
        "timeline": timeline,
    }


def build_foreshadow_tracker(
    session: Session,
    project_id: str,
    *,
    stale_chapter_gap: int = 8,
) -> dict[str, Any]:
    """伏笔追踪页数据：全部已确认伏笔 + 待确认伏笔线索 + 提醒统计。"""
    chapters = session.exec(
        select(Chapter)
        .where(Chapter.project_id == project_id)
        .order_by(Chapter.chapter_no.asc())
    ).all()
    written_chapter_nos = [
        chapter.chapter_no
        for chapter in chapters
        if chapter.chapter_no is not None and int(chapter.word_count or 0) > 0
    ]
    # build_continuity_overview 内部用 current_chapter_no - 1 作为“已推进到的章节”。
    current_chapter_no = max(written_chapter_nos) + 1 if written_chapter_nos else None
    overview = build_continuity_overview(
        session,
        project_id,
        current_chapter_no=current_chapter_no,
        stale_chapter_gap=stale_chapter_gap,
        timeline_limit=1,
        foreshadow_limit=2000,
    )
    foreshadows = overview.get("foreshadows") or []
    open_count = sum(1 for item in foreshadows if item.get("status") == "open")
    advanced_count = sum(1 for item in foreshadows if item.get("status") == "advanced")
    recovered_count = sum(1 for item in foreshadows if item.get("status") == "recovered")
    reminder_count = sum(1 for item in foreshadows if item.get("needs_reminder"))
    total = len(foreshadows)

    chapter_map = {chapter.id: (chapter.chapter_no, chapter.title) for chapter in chapters}
    proposed_facts = session.exec(
        select(FactEvent)
        .where(
            FactEvent.project_id == project_id,
            FactEvent.status == "proposed",
        )
        .order_by(desc(FactEvent.created_at))
        .limit(300)
    ).all()
    proposed: list[dict[str, Any]] = []
    for fact in proposed_facts:
        if not fact.event_type.startswith("foreshadow_"):
            continue
        fact_dict = fact_to_dict(fact)
        payload = fact_dict.get("payload") or {}
        chapter_no, chapter_title = chapter_map.get(fact.chapter_id, (None, None))
        operation = {
            "foreshadow_plant": "plant",
            "foreshadow_advance": "advance",
            "foreshadow_recover": "recover",
        }.get(fact.event_type, payload.get("operation") or "plant")
        proposed.append(
            {
                "id": fact.id,
                "chapter_id": fact.chapter_id,
                "chapter_no": chapter_no,
                "chapter_title": chapter_title,
                "operation": operation,
                "operation_label": {
                    "plant": "埋设",
                    "advance": "推进",
                    "recover": "回收",
                }.get(operation, operation),
                "title": payload.get("foreshadow_title")
                or fact.entity_name
                or fact.content[:40],
                "content": fact.content,
                "foreshadow_key": payload.get("foreshadow_key"),
                "created_at": fact_dict.get("created_at"),
            }
        )

    return {
        "progress_chapter_no": overview.get("progress_chapter_no", 0),
        "stale_chapter_gap": stale_chapter_gap,
        "stats": {
            "total": total,
            "open": open_count,
            "advanced": advanced_count,
            "recovered": recovered_count,
            "open_total": open_count + advanced_count,
            "needs_reminder": reminder_count,
            "recovery_rate": round(recovered_count * 100 / total) if total else 0,
            "proposed_count": len(proposed),
        },
        "foreshadows": foreshadows,
        "proposed": proposed,
    }


def create_manual_foreshadow_event(
    session: Session,
    *,
    project_id: str,
    title: str | None,
    operation: str,
    content: str,
    chapter_id: str | None = None,
    target_key: str | None = None,
) -> FactEvent:
    """手工新增伏笔，或给已有伏笔追加推进/回收记录。"""
    operation = str(operation or "").strip().lower()
    if operation not in FORESHADOW_OPERATIONS:
        raise ValueError("operation 只能是 plant、advance 或 recover")
    clean_content = str(content or "").strip()
    if not clean_content:
        raise ValueError("伏笔内容不能为空")
    if len(clean_content) > 4000:
        clean_content = clean_content[:4000]

    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()[:200]
    clean_target_key = str(target_key or "").strip()[:200] or None
    if clean_target_key:
        if not clean_title:
            clean_title = "未命名伏笔"
    elif not clean_title:
        raise ValueError("新增伏笔需要填写标题")

    if chapter_id:
        chapter = session.get(Chapter, chapter_id)
        if chapter is None or chapter.project_id != project_id:
            raise ValueError("章节不属于当前项目")

    payload: dict[str, Any] = {
        "operation": operation,
        "foreshadow_title": clean_title or "未命名伏笔",
    }
    if clean_target_key:
        payload["foreshadow_group"] = clean_target_key
    else:
        payload["foreshadow_key"] = f"manual_{uuid4().hex[:12]}"

    fact = FactEvent(
        project_id=project_id,
        chapter_id=chapter_id or None,
        chapter_version_id=None,
        event_type=FORESHADOW_OPERATIONS[operation],
        entity_type="foreshadow",
        entity_name=clean_title or "未命名伏笔",
        content=clean_content,
        payload_json=json.dumps(payload, ensure_ascii=False),
        source="manual",
        status="confirmed",
        confidence=1.0,
        confirmed_at=datetime.now(timezone.utc),
    )
    session.add(fact)
    session.commit()
    session.refresh(fact)
    return fact


def _latest_blueprint_text(session: Session, chapter_id: str) -> str:
    version = session.exec(
        select(ChapterVersion)
        .where(
            ChapterVersion.chapter_id == chapter_id,
            ChapterVersion.kind == "blueprint",
        )
        .order_by(desc(ChapterVersion.version_no))
    ).first()
    if version is None or not version.structured_json:
        return ""

    try:
        blueprint = json.loads(version.structured_json)
    except json.JSONDecodeError:
        return ""
    return json.dumps(blueprint, ensure_ascii=False)


def _query_terms(text: str) -> set[str]:
    """生成轻量检索词：英文/数字词 + 中文二元组。

    本地原型不引入向量数据库；章节蓝图通常已包含本章主要实体名，
    精确名称匹配和中文二元组足以完成第一版相关性排序。
    """
    lowered = (text or "").lower()
    terms = set(re.findall(r"[a-z0-9_]{2,}", lowered))
    chinese_runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    for run in chinese_runs:
        if len(run) == 1:
            terms.add(run)
        else:
            terms.update(run[index : index + 2] for index in range(len(run) - 1))
    return terms


def _text_relevance(candidate: str, query_terms: set[str]) -> float:
    if not query_terms or not candidate:
        return 0.0
    candidate_terms = _query_terms(candidate)
    if not candidate_terms:
        return 0.0
    overlap = len(query_terms & candidate_terms)
    return min(4.0, overlap * 0.25)


def _recency_score(chapter_no: int | None, current_chapter_no: int | None) -> float:
    if chapter_no is None or current_chapter_no is None:
        return 0.0
    gap = max(0, current_chapter_no - 1 - chapter_no)
    return max(0.0, 1.5 - gap * 0.15)


def _split_content_chunks(content: str, chunk_size: int = 320) -> list[str]:
    """把历史正文切成适合检索和注入的短片段。"""
    text = re.sub(r"\s+", " ", content or "").strip()
    if not text:
        return []

    paragraphs = [part.strip() for part in re.split(r"\n+", content) if part.strip()]
    chunks: list[str] = []

    for paragraph in paragraphs:
        paragraph = re.sub(r"\s+", " ", paragraph).strip()
        if len(paragraph) <= chunk_size + 80:
            chunks.append(paragraph)
            continue

        sentences = re.findall(r"[^。！？!?；;]+[。！？!?；;]?", paragraph)
        buffer = ""
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(buffer) + len(sentence) <= chunk_size:
                buffer += sentence
                continue
            if buffer:
                chunks.append(buffer)
            if len(sentence) <= chunk_size:
                buffer = sentence
            else:
                for start in range(0, len(sentence), chunk_size - 60):
                    piece = sentence[start : start + chunk_size]
                    if piece:
                        chunks.append(piece)
                buffer = ""
        if buffer:
            chunks.append(buffer)

    return [chunk for chunk in chunks if len(chunk) >= 24]


def search_history_excerpts(
    session: Session,
    project_id: str,
    current_chapter: Chapter,
    query_terms: set[str],
    query_text: str,
    *,
    max_chapters: int = 30,
    max_items: int = 6,
) -> dict[str, Any]:
    """从较早章节正文中做无向量关键词片段检索。

    紧邻上一章由“结尾续写”负责，因此这里跳过 current-1，避免同一内容重复占预算。
    """
    if not query_terms or current_chapter.chapter_no is None:
        return {"lines": [], "candidates": 0, "scanned_chapters": 0}

    chapters = session.exec(
        select(Chapter)
        .where(
            Chapter.project_id == project_id,
            Chapter.chapter_no < current_chapter.chapter_no - 1,
        )
        .order_by(desc(Chapter.chapter_no))
        .limit(max_chapters)
    ).all()

    ranked: list[tuple[float, str]] = []
    scanned = 0

    for chapter in chapters:
        version = get_latest_content_version(session, chapter.id)
        if version is None or not version.content_md:
            continue
        scanned += 1

        chapter_best: list[tuple[float, str]] = []
        for chunk in _split_content_chunks(version.content_md):
            chunk_terms = _query_terms(chunk)
            overlap = len(query_terms & chunk_terms)
            exact_bonus = 0.0
            if len(query_text) >= 2:
                # 蓝图/标题中的连续中文短语如果原样出现在片段里，通常是强相关召回。
                for phrase in re.findall(r"[\u4e00-\u9fffA-Za-z0-9_]{3,20}", query_text):
                    if phrase in chunk:
                        exact_bonus += 1.2
                        break

            if overlap < 3 and exact_bonus == 0.0:
                continue

            score = (
                min(6.0, overlap * 0.35)
                + exact_bonus
                + _recency_score(chapter.chapter_no, current_chapter.chapter_no)
            )
            line = (
                f"- 第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》片段："
                f"{chunk[:360]}"
            )
            chapter_best.append((score, line))

        chapter_best.sort(key=lambda item: item[0], reverse=True)
        ranked.extend(chapter_best[:2])

    ranked.sort(key=lambda item: item[0], reverse=True)
    lines = [line for _, line in ranked[:max_items]]
    return {
        "lines": lines,
        "candidates": len(ranked),
        "scanned_chapters": scanned,
    }


def _fit_lines(lines: list[str], budget: int, item_max_chars: int) -> tuple[str, int, int]:
    selected: list[str] = []
    used = 0
    omitted = 0
    included_count = 0

    for raw_line in lines:
        line = re.sub(r"\s+", " ", raw_line).strip()
        if len(line) > item_max_chars:
            line = line[: item_max_chars - 1] + "…"

        if used + len(line) + 1 > budget:
            remaining = budget - used - 2
            if remaining >= 80:
                line = line[:remaining] + "…"
            else:
                omitted += 1
                continue

        selected.append(line)
        used += len(line) + 1
        included_count += 1

    if omitted:
        note = f"……另有 {omitted} 条低优先级记录因上下文预算省略"
        if used + len(note) + 1 <= budget + 80:
            selected.append(note)

    return "\n".join(selected), included_count, omitted


def build_continuity_bundle(
    session: Session,
    project_id: str,
    chapter: Chapter,
    *,
    max_chars: int = 6000,
    purpose: str | None = None,
    material_id: str | None = None,
) -> dict[str, Any]:
    """按相关性和字符预算组装连续性上下文，并返回裁剪统计。

    purpose 为 "draft" 时注入已选用的正文风格模板与个人范文；
    为 "polish" 时注入正文润色模板与个人范文（可由 material_id 指定本次模板）。
    """
    max_chars = max(800, int(max_chars))

    previous_chapter = _get_previous_chapter(session, chapter)
    previous_tail = _previous_chapter_tail(
        session,
        chapter,
        tail_chars=min(700, max_chars // 4),
        recap_chars=min(500, max_chars // 10),
        previous=previous_chapter,
    )
    recent_recaps, recent_recap_count = _recent_recap_context(
        session,
        chapter,
        excluded_chapter_id=previous_chapter.id if previous_chapter else None,
        max_chars=min(700, max_chars // 8),
    )

    previous_context_parts = [
        part for part in (recent_recaps, previous_tail) if part
    ]
    previous_context = "\n\n".join(previous_context_parts) or None

    timeline_anchor_section = ""
    timeline_anchor_stats: dict[str, Any] = {"included": False, "anchors": 0, "chars": 0}
    try:
        from app.services import timeline_anchor_service

        project = session.get(Project, project_id)
        if project is not None:
            blueprint_text = _latest_blueprint_text(session, chapter.id)
            try:
                blueprint_dict = json.loads(blueprint_text) if blueprint_text else {}
            except Exception:  # noqa: BLE001
                blueprint_dict = {}
            if not isinstance(blueprint_dict, dict):
                blueprint_dict = {}
            timeline_anchor_section, timeline_anchor_stats = (
                timeline_anchor_service.build_timeline_anchor_context(
                    session,
                    project,
                    chapter,
                    blueprint_dict,
                    max_chars=min(900, max(360, max_chars // 5)),
                )
            )
    except Exception:  # noqa: BLE001 - 锚点卡失败不能阻断正文生成
        timeline_anchor_section = ""
        timeline_anchor_stats = {"included": False, "anchors": 0, "chars": 0}

    knowledge_section = ""
    knowledge_stats: dict[str, Any] = {
        "included": False,
        "characters": 0,
        "entries": 0,
        "chars": 0,
    }
    try:
        from app.services import knowledge_service

        knowledge_section, knowledge_stats = knowledge_service.build_knowledge_context(
            session,
            project_id,
            chapter,
            max_chars=min(700, max(320, max_chars // 6)),
        )
    except Exception:  # noqa: BLE001 - 认知边界卡失败不能阻断正文生成
        knowledge_section = ""
        knowledge_stats = {"included": False, "characters": 0, "entries": 0, "chars": 0}

    query_text = "\n".join(
        [
            chapter.title or "",
            chapter.summary or "",
            chapter.recap or "",
            _latest_blueprint_text(session, chapter.id),
        ]
    )
    query_terms = _query_terms(query_text)
    settings_section = setting_service.build_settings_context(
        session,
        project_id,
        chapter,
        max_chars=min(2400, max(700, max_chars // 3)),
    )
    from app.services.inspiration_service import build_chapter_volume_goal_context

    volume_goal_section = build_chapter_volume_goal_context(session, chapter)

    materials_section = ""
    materials_stats: dict[str, Any] = {
        "included": False,
        "chars": 0,
        "titles": [],
        "stages": [],
        "warnings": [],
    }
    if purpose in {"draft", "polish"}:
        from app.services import materials_service

        materials_section, materials_stats = materials_service.build_stage_materials_context(
            session,
            project_id,
            "draft" if purpose == "draft" else "polish",
            include_sample=True,
            max_chars=min(1800, max(600, max_chars // 3)),
            material_id=material_id if purpose == "polish" else None,
            chapter=chapter,
        )

    overview = build_continuity_overview(
        session,
        project_id,
        current_chapter_no=chapter.chapter_no,
    )

    ranked_entities: list[tuple[float, dict[str, Any], list[str]]] = []
    for entity in overview["entities"]:
        parts: list[str] = []
        if entity.get("current_state"):
            parts.append(f"当前状态：{entity['current_state']}")
        facts = [item["content"] for item in entity.get("static_facts", [])[:3]]
        if facts:
            parts.append("既定信息：" + "；".join(facts))
        if not parts:
            continue

        name = entity["entity_name"]
        body = " | ".join(parts)
        candidate_text = f"{name} {body}"
        exact_name_score = 6.0 if name and name != "未命名实体" and name in query_text else 0.0
        score = (
            exact_name_score
            + _text_relevance(candidate_text, query_terms)
            + min(1.0, entity.get("mention_count", 0) * 0.15)
            + _recency_score(entity.get("last_chapter_no"), chapter.chapter_no)
        )
        line = f"- [{entity['entity_type']}·{name}] {body}"
        ranked_entities.append((score, entity, [line]))

    ranked_entities.sort(key=lambda item: item[0], reverse=True)
    total_entities = len(ranked_entities)
    entity_limit = 30
    foreshadow_limit = 40
    try:
        from app.services import generation_settings_service

        gen_config = generation_settings_service.get_effective_generation_config()
        entity_limit = max(1, int(gen_config.get("context_max_entities") or 30))
        foreshadow_limit = max(1, int(gen_config.get("context_max_foreshadows") or 40))
    except Exception:  # noqa: BLE001 - 配置读取失败时沿用默认活跃上限
        pass
    entity_lines = [item[2][0] for item in ranked_entities][:entity_limit]
    entity_limited = total_entities > len(entity_lines)

    active_foreshadows = [
        item for item in overview["foreshadows"] if item["status"] != "recovered"
    ]
    status_names = {"open": "待推进", "advanced": "已推进待回收"}
    ranked_foreshadows: list[tuple[float, str]] = []

    for item in active_foreshadows:
        reminder = f"（提醒：{item['reminder_reason']}）" if item.get("needs_reminder") else ""
        line = (
            f"- [{status_names.get(item['status'], item['status'])}] "
            f"{item['title']}：{item['latest_content']}{reminder}"
        )
        score = (
            2.0
            + (2.5 if item.get("needs_reminder") else 0.0)
            + (0.8 if item["status"] == "advanced" else 0.0)
            + _text_relevance(
                f"{item.get('title', '')} {item.get('latest_content', '')}",
                query_terms,
            )
            + _recency_score(item.get("latest_chapter_no"), chapter.chapter_no)
        )
        ranked_foreshadows.append((score, line))

    ranked_foreshadows.sort(key=lambda item: item[0], reverse=True)
    total_foreshadows = len(ranked_foreshadows)
    foreshadow_lines = [line for _, line in ranked_foreshadows][:foreshadow_limit]
    foreshadow_limited = total_foreshadows > len(foreshadow_lines)

    history = search_history_excerpts(
        session,
        project_id,
        chapter,
        query_terms,
        query_text,
    )
    history_lines = history["lines"]

    content_budget = max(
        400,
        max_chars
        - len(previous_context or "")
        - len(timeline_anchor_section or "")
        - len(knowledge_section or "")
        - len(settings_section or "")
        - len(volume_goal_section or "")
        - len(materials_section or "")
        - 260,
    )
    weighted_sections = [
        ("history", history_lines, 0.28, 380),
        ("entity", entity_lines, 0.42, 520),
        ("foreshadow", foreshadow_lines, 0.30, 360),
    ]
    active_weight = sum(weight for _, lines, weight, _ in weighted_sections if lines) or 1.0

    fitted: dict[str, tuple[str, int, int]] = {}
    for name, lines, weight, item_max_chars in weighted_sections:
        budget = int(content_budget * weight / active_weight) if lines else 0
        fitted[name] = _fit_lines(lines, budget, item_max_chars=item_max_chars)

    history_text, history_included, history_omitted = fitted["history"]
    entity_text, entity_included, entity_omitted = fitted["entity"]
    foreshadow_text, foreshadow_included, foreshadow_omitted = fitted["foreshadow"]

    sections: list[str] = []
    if previous_context:
        sections.append(previous_context)
    if timeline_anchor_section:
        sections.append(timeline_anchor_section)
    if knowledge_section:
        sections.append(knowledge_section)
    if settings_section:
        sections.append(settings_section)
    if volume_goal_section:
        sections.append(volume_goal_section)
    if materials_section:
        sections.append(materials_section)
    if history_text:
        sections.append("相关历史正文片段：\n" + history_text)
    if entity_text:
        sections.append("实体状态卡：\n" + entity_text)
    if foreshadow_text:
        sections.append("未回收伏笔：\n" + foreshadow_text)

    context = "\n\n".join(sections) if sections else "暂无已确认的跨章事实、状态变化、伏笔或相关历史片段。"
    if len(context) > max_chars:
        context = context[: max_chars - 1] + "…"

    stats = {
        "max_chars": max_chars,
        "total_chars": len(context),
        "previous_tail_included": bool(previous_tail),
        "previous_recap_included": bool(
            previous_tail and "章节回顾：" in previous_tail
        ),
        "recent_recap_included": recent_recap_count,
        "recent_recap_chars": len(recent_recaps or ""),
        "timeline_anchor_included": bool(timeline_anchor_stats.get("included")),
        "timeline_anchors": int(timeline_anchor_stats.get("anchors", 0) or 0),
        "timeline_anchor_chars": int(timeline_anchor_stats.get("chars", 0) or 0),
        "knowledge_included": bool(knowledge_stats.get("included")),
        "knowledge_characters": int(knowledge_stats.get("characters", 0) or 0),
        "knowledge_entries": int(knowledge_stats.get("entries", 0) or 0),
        "knowledge_chars": int(knowledge_stats.get("chars", 0) or 0),
        "settings_included": bool(settings_section),
        "settings_chars": len(settings_section),
        "volume_goal_included": bool(volume_goal_section),
        "volume_goal_chars": len(volume_goal_section),
        "materials_included": bool(materials_stats.get("included")),
        "materials_chars": int(materials_stats.get("chars", 0) or 0),
        "material_titles": list(materials_stats.get("titles", [])),
        "materials_warnings": list(materials_stats.get("warnings", [])),
        "context_purpose": purpose,
        "history_scanned_chapters": history["scanned_chapters"],
        "history_candidates": history["candidates"],
        "history_included": history_included,
        "history_omitted": history_omitted,
        "entity_candidates": total_entities,
        "entity_active_limit": entity_limit,
        "entity_limited": entity_limited,
        "entity_included": entity_included,
        "entity_omitted": entity_omitted,
        "foreshadow_candidates": total_foreshadows,
        "foreshadow_active_limit": foreshadow_limit,
        "foreshadow_limited": foreshadow_limited,
        "foreshadow_included": foreshadow_included,
        "foreshadow_omitted": foreshadow_omitted,
        "truncated": (
            history_omitted > 0
            or entity_omitted > 0
            or foreshadow_omitted > 0
            or entity_limited
            or foreshadow_limited
            or len(context) >= max_chars
        ),
    }
    return {"context": context, "stats": stats}


def build_continuity_context(
    session: Session,
    project_id: str,
    chapter: Chapter,
    *,
    purpose: str | None = None,
    material_id: str | None = None,
) -> str:
    """组装当前章节生成所需的最小连续性上下文。"""
    max_chars = 6000
    try:
        from app.services import generation_settings_service

        max_chars = generation_settings_service.get_runtime_context_chars()
    except Exception:  # noqa: BLE001
        pass
    return build_continuity_bundle(
        session,
        project_id,
        chapter,
        max_chars=max_chars,
        purpose=purpose,
        material_id=material_id,
    )["context"]


def _semantic_recall_query(chapter: Chapter, blueprint_text: str) -> str:
    parts = [
        chapter.title or "",
        chapter.summary or "",
        chapter.recap or "",
        blueprint_text or "",
    ]
    text = "\n".join(part.strip() for part in parts if part and part.strip())
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1200]


async def _build_semantic_recall_section(
    session: Session,
    project_id: str,
    chapter: Chapter,
    *,
    max_chars: int,
) -> tuple[str, dict[str, Any]]:
    """使用现有 AI 语义检索召回当前章之前的相关正文片段。

    任何失败都返回空片段并记录到 stats，不阻断正文生成 / 审稿 / 修复主流程。
    """
    meta: dict[str, Any] = {
        "enabled": True,
        "applied": False,
        "fallback": False,
        "cached": False,
        "included": 0,
        "chars": 0,
        "notice": "",
    }
    try:
        project = session.get(Project, project_id)
        if project is None:
            meta["notice"] = "项目不存在，跳过语义召回。"
            return "", meta
        blueprint_text = _latest_blueprint_text(session, chapter.id)
        query = _semantic_recall_query(chapter, blueprint_text)
        if not query:
            meta["notice"] = "当前章节缺少标题、摘要和蓝图，跳过语义召回。"
            return "", meta
        meta["query_chars"] = len(query)

        from app.services import search_service

        result = await search_service.search_project_content_semantic(
            session,
            project,
            query,
            scope="current",
            limit=8,
        )
        semantic = result.get("semantic") or {}
        meta["applied"] = bool(semantic.get("applied"))
        meta["fallback"] = bool(semantic.get("fallback"))
        meta["cached"] = bool(semantic.get("cached"))
        meta["notice"] = str(semantic.get("notice") or "")[:240]
        if semantic.get("interpretation"):
            meta["interpretation"] = str(semantic["interpretation"])[:240]
        if semantic.get("keywords"):
            meta["keywords"] = list(semantic["keywords"])[:8]

        selected: list[str] = []
        seen_signatures: set[tuple[str, str]] = set()
        for item in result.get("items") or []:
            if not isinstance(item, dict):
                continue
            if item.get("chapter_id") == chapter.id:
                continue
            chapter_no = item.get("chapter_no")
            if chapter_no is not None and chapter.chapter_no is not None:
                if int(chapter_no) >= int(chapter.chapter_no):
                    continue
            snippet = re.sub(r"\s+", " ", str(item.get("snippet") or "")).strip()
            if not snippet:
                continue
            signature = (str(item.get("chapter_id") or ""), snippet[:80])
            if signature in seen_signatures:
                continue
            seen_signatures.add(signature)
            title = str(item.get("chapter_title") or "未命名")
            selected.append(f"- 第 {chapter_no if chapter_no is not None else '?'} 章《{title}》：「{snippet}」")
            if len(selected) >= 4:
                break

        if not selected:
            meta["notice"] = meta["notice"] or "语义召回未命中当前章之前的正文片段。"
            return "", meta

        header = "AI 语义召回的相关前文（按语义相关度排序，仅作参考；如与当前蓝图或设定冲突，以当前蓝图与设定为准）："
        body_lines: list[str] = []
        used = len(header)
        for line in selected:
            if len(line) > 420:
                line = line[:419].rstrip() + "…"
            if used + len(line) + 1 > max_chars:
                break
            body_lines.append(line)
            used += len(line) + 1
        if not body_lines:
            meta["notice"] = "语义召回预算不足，未注入片段。"
            return "", meta
        section = header + "\n" + "\n".join(body_lines)
        meta["included"] = len(body_lines)
        meta["chars"] = len(section)
        return section, meta
    except Exception as exc:  # noqa: BLE001 - 语义召回失败必须回退本地上下文
        meta["notice"] = f"语义召回失败，已回退本地上下文：{exc}"[:240]
        return "", meta


async def _build_continuity_bundle_async_impl(
    session: Session,
    project_id: str,
    chapter: Chapter,
    *,
    max_chars: int = 6000,
    purpose: str | None = None,
    material_id: str | None = None,
) -> dict[str, Any]:
    """连续性上下文异步版本：可选叠加 AI 语义召回，失败自动回退本地关键词。"""
    try:
        from app.services import generation_settings_service

        semantic_enabled = generation_settings_service.is_context_semantic_enabled()
    except Exception:  # noqa: BLE001
        semantic_enabled = False

    if not semantic_enabled:
        bundle = build_continuity_bundle(
            session,
            project_id,
            chapter,
            max_chars=max_chars,
            purpose=purpose,
            material_id=material_id,
        )
        bundle["stats"]["semantic_recall"] = {"enabled": False, "included": 0, "chars": 0}
        return bundle

    total_budget = max(800, int(max_chars))
    semantic_budget = min(1500, max(500, total_budget // 4))
    base_budget = max(800, total_budget - semantic_budget - 2)
    bundle = build_continuity_bundle(
        session,
        project_id,
        chapter,
        max_chars=base_budget,
        purpose=purpose,
        material_id=material_id,
    )
    section, semantic_meta = await _build_semantic_recall_section(
        session,
        project_id,
        chapter,
        max_chars=semantic_budget,
    )
    context = bundle["context"]
    if section:
        combined = f"{context}\n\n{section}" if context else section
        if len(combined) > total_budget:
            combined = combined[: total_budget - 1].rstrip() + "…"
            bundle["stats"]["truncated"] = True
        context = combined
    bundle["context"] = context
    bundle["stats"]["total_chars"] = len(context)
    bundle["stats"]["semantic_recall"] = semantic_meta
    if section:
        bundle["stats"]["truncated"] = bool(bundle["stats"].get("truncated")) or len(context) >= total_budget
    return bundle


_CONTEXT_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CONTEXT_CACHE_LOCK = threading.RLock()
_CONTEXT_CACHE_MAX_ENTRIES = 64


def clear_context_cache(prefix: str | None = None) -> None:
    """清空上下文缓存；prefix 可只清某个项目。"""
    with _CONTEXT_CACHE_LOCK:
        if not prefix:
            _CONTEXT_CACHE.clear()
            return
        for key in [k for k in _CONTEXT_CACHE if k.startswith(prefix)]:
            _CONTEXT_CACHE.pop(key, None)


def _cache_state_stamp(session: Session, project_id: str, chapter: Chapter) -> str:
    parts: list[str] = [
        project_id,
        chapter.id,
        str(chapter.chapter_no),
        str(chapter.updated_at),
        str(chapter.current_version_id),
        str(chapter.summary or ""),
        str(chapter.recap or ""),
        str(chapter.blueprint_json or ""),
    ]
    model_specs = (
        (FactEvent, True),
        (SettingEntry, True),
        (SettingRelationship, True),
        (MaterialItem, True),
        (Outline, False),
        (VolumeGoal, True),
    )
    for model, has_updated in model_specs:
        try:
            cols = [func.count(model.id)]
            if has_updated and hasattr(model, "updated_at"):
                cols.append(func.max(model.updated_at))
            elif hasattr(model, "created_at"):
                cols.append(func.max(model.created_at))
            row = session.exec(
                select(*cols).where(model.project_id == project_id)
            ).one()
            parts.append(f"{model.__name__}:{row[0]}:{row[1] if len(row) > 1 else ''}")
        except Exception:  # noqa: BLE001 - 状态戳查询失败只降低缓存命中率
            parts.append(f"{model.__name__}:err")
    try:
        version_row = session.exec(
            select(func.count(ChapterVersion.id)).where(
                ChapterVersion.chapter_id == chapter.id
            )
        ).one()
        parts.append(f"versions:{version_row}")
    except Exception:  # noqa: BLE001
        parts.append("versions:err")
    return "|".join(parts)


async def build_continuity_bundle_async(
    session: Session,
    project_id: str,
    chapter: Chapter,
    *,
    max_chars: int = 6000,
    purpose: str | None = None,
    material_id: str | None = None,
) -> dict[str, Any]:
    """连续性上下文异步入口：按数据库状态戳做短 TTL 缓存，命中时避免重复语义召回与拼装。"""
    ttl = 0
    config_stamp = ""
    try:
        from app.services import generation_settings_service

        ttl = int(generation_settings_service.get_context_cache_ttl_seconds() or 0)
        # 生成设置（语义召回开关、禁用词、压缩阈值等）变化时必须换 key，
        # 否则缓存会返回旧配置下拼装的上下文。
        if ttl > 0:
            config_stamp = json.dumps(
                generation_settings_service.get_stored_config(),
                sort_keys=True,
                ensure_ascii=False,
                default=str,
            )
    except Exception:  # noqa: BLE001
        ttl = 0
    if ttl <= 0:
        bundle = await _build_continuity_bundle_async_impl(
            session,
            project_id,
            chapter,
            max_chars=max_chars,
            purpose=purpose,
            material_id=material_id,
        )
        bundle["stats"]["context_cache_hit"] = False
        return bundle

    stamp = _cache_state_stamp(session, project_id, chapter)
    raw_key = f"{stamp}|{max_chars}|{purpose or ''}|{material_id or ''}|{config_stamp}"
    cache_key = f"{project_id}:" + hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    now = time.monotonic()
    with _CONTEXT_CACHE_LOCK:
        cached = _CONTEXT_CACHE.get(cache_key)
        if cached and cached[0] > now:
            result = copy.deepcopy(cached[1])
            result.setdefault("stats", {})["context_cache_hit"] = True
            return result
        if cached:
            _CONTEXT_CACHE.pop(cache_key, None)

    bundle = await _build_continuity_bundle_async_impl(
        session,
        project_id,
        chapter,
        max_chars=max_chars,
        purpose=purpose,
        material_id=material_id,
    )
    bundle.setdefault("stats", {})["context_cache_hit"] = False
    stored = copy.deepcopy(bundle)
    stored["stats"]["context_cache_hit"] = False
    with _CONTEXT_CACHE_LOCK:
        if len(_CONTEXT_CACHE) >= _CONTEXT_CACHE_MAX_ENTRIES:
            # 先清过期项，再淘汰最早过期的一项。
            expired = [k for k, (exp, _) in _CONTEXT_CACHE.items() if exp <= now]
            for key in expired:
                _CONTEXT_CACHE.pop(key, None)
            if len(_CONTEXT_CACHE) >= _CONTEXT_CACHE_MAX_ENTRIES:
                oldest = min(_CONTEXT_CACHE.items(), key=lambda item: item[1][0])[0]
                _CONTEXT_CACHE.pop(oldest, None)
        _CONTEXT_CACHE[cache_key] = (now + ttl, stored)
    return bundle


async def build_continuity_context_async(
    session: Session,
    project_id: str,
    chapter: Chapter,
    *,
    purpose: str | None = None,
    material_id: str | None = None,
) -> str:
    max_chars = 6000
    try:
        from app.services import generation_settings_service

        max_chars = generation_settings_service.get_runtime_context_chars()
    except Exception:  # noqa: BLE001
        pass
    bundle = await build_continuity_bundle_async(
        session,
        project_id,
        chapter,
        max_chars=max_chars,
        purpose=purpose,
        material_id=material_id,
    )
    return bundle["context"]
