from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, desc, select

from app.models import Chapter, ChapterVersion, FactEvent
from app.services.review_service import get_latest_content_version

FACT_TYPES = {"fact", "state_change"}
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
    "other",
}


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

        result.append(
            {
                "event_type": event_type,
                "entity_type": entity_type,
                "entity_name": str(item.get("entity_name") or "").strip()[:100] or None,
                "content": content[:2000],
                "confidence": confidence,
                "payload": {
                    "operation": operation or None,
                },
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
    fact.status = status
    fact.confirmed_at = datetime.now(timezone.utc) if status == "confirmed" else None
    session.add(fact)
    session.commit()
    session.refresh(fact)
    return fact


def _previous_chapter_tail(session: Session, chapter: Chapter, tail_chars: int = 700) -> str | None:
    previous = session.exec(
        select(Chapter)
        .where(
            Chapter.project_id == chapter.project_id,
            Chapter.chapter_no < chapter.chapter_no,
        )
        .order_by(desc(Chapter.chapter_no))
    ).first()
    if previous is None:
        return None

    version = get_latest_content_version(session, previous.id)
    if version is None or not version.content_md:
        return None

    text = re.sub(r"\s+", " ", version.content_md).strip()
    if len(text) > tail_chars:
        text = "……" + text[-tail_chars:]
    return f"第 {previous.chapter_no} 章《{previous.title or '未命名'}》结尾：{text}"


def build_continuity_context(
    session: Session,
    project_id: str,
    chapter: Chapter,
) -> str:
    """组装当前章节生成所需的最小连续性上下文。

    当前版本只使用已确认事实和伏笔，避免未经人工确认的抽取噪声直接污染生成。
    """
    sections: list[str] = []

    previous_tail = _previous_chapter_tail(session, chapter)
    if previous_tail:
        sections.append(previous_tail)

    facts = session.exec(
        select(FactEvent)
        .where(
            FactEvent.project_id == project_id,
            FactEvent.status == "confirmed",
            FactEvent.event_type.in_(["fact", "state_change"]),
        )
        .order_by(desc(FactEvent.confirmed_at), desc(FactEvent.created_at))
        .limit(40)
    ).all()

    if facts:
        lines = []
        for fact in reversed(facts):
            entity = f"（{fact.entity_name}）" if fact.entity_name else ""
            kind = "状态变化" if fact.event_type == "state_change" else "既定事实"
            lines.append(f"- [{kind}]{entity} {fact.content}")
        sections.append("已确认事实与最新状态：\n" + "\n".join(lines))

    foreshadows = session.exec(
        select(FactEvent)
        .where(
            FactEvent.project_id == project_id,
            FactEvent.status == "confirmed",
            FactEvent.event_type.like("foreshadow_%"),
        )
        .order_by(desc(FactEvent.created_at))
        .limit(30)
    ).all()

    if foreshadows:
        operation_names = {
            "foreshadow_plant": "埋设",
            "foreshadow_advance": "推进",
            "foreshadow_recover": "回收",
        }
        lines = []
        for item in reversed(foreshadows):
            label = operation_names.get(item.event_type, "伏笔")
            lines.append(f"- [{label}] {item.content}")
        sections.append("伏笔台账：\n" + "\n".join(lines))

    if not sections:
        return "暂无已确认的跨章事实、状态变化或伏笔记录。"

    return "\n\n".join(sections)
