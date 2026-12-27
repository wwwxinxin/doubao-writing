from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from app.models import Chapter, CharacterStateEvent, FactEvent, SettingEntry
from app.services import fact_service

GC_ACTIONS = (
    "rejected_facts",
    "recovered_foreshadows",
    "inactive_characters",
    "resolved_threats",
)
DEFAULT_INACTIVE_GAP = 8
THREAT_RESOLVED_RE = re.compile(
    r"(已经?|彻底)?(解除|解决|化解|消除|清除|结束|失效|摧毁|关闭|收押|击退|击败|消灭|平息|瓦解|制服)"
)
THREAT_NEGATION_RE = re.compile(
    r"(尚未|还未|还没|未能|没能|没有|并未|未|没|无法|不能|不会|并非|不是|不曾|难以|尚待|有待|还需|仍需)"
)
THREAT_RESURGENCE_RE = re.compile(
    r"(再次|再度|重新|又|卷土重来|复活|复苏|反扑|回归|重现|死灰复燃)"
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _payload_of(fact: FactEvent) -> dict[str, Any]:
    try:
        payload = json.loads(fact.payload_json or "{}")
    except (TypeError, json.JSONDecodeError):
        payload = {}
    return payload if isinstance(payload, dict) else {}


def _chapter_progress(session: Session, project_id: str) -> int:
    chapters = session.exec(
        select(Chapter).where(Chapter.project_id == project_id)
    ).all()
    return max(
        (int(chapter.chapter_no or 0) for chapter in chapters if int(chapter.word_count or 0) > 0),
        default=0,
    )


def _is_threat_resolved(fact: FactEvent) -> bool:
    payload = _payload_of(fact)
    if payload.get("resolved") is True or payload.get("closed") is True:
        return True
    status = str(payload.get("status") or "").strip().lower()
    if status in {"resolved", "closed", "archived", "解除", "已解除", "已解决"}:
        return True
    content = (fact.content or "").strip()
    matches = list(THREAT_RESOLVED_RE.finditer(content))
    if not matches:
        return False
    # 只看最后一次状态表述，避免“先解决、后复活”或“未能解决”被误判。
    last = matches[-1]
    clause_prefix = re.split(r"[，。；！？,.;!?\n]", content[: last.start()])[-1]
    if THREAT_NEGATION_RE.search(clause_prefix):
        return False
    suffix = content[last.end() :]
    if THREAT_RESURGENCE_RE.search(suffix):
        return False
    return True


def preview_gc(
    session: Session,
    project_id: str,
    *,
    stale_gap: int = DEFAULT_INACTIVE_GAP,
) -> dict[str, Any]:
    gap = max(1, min(100, int(stale_gap or DEFAULT_INACTIVE_GAP)))
    progress_chapter_no = _chapter_progress(session, project_id)
    facts = list(
        session.exec(
            select(FactEvent)
            .where(FactEvent.project_id == project_id)
            .order_by(FactEvent.created_at.asc())
        ).all()
    )
    status_counts = {"proposed": 0, "confirmed": 0, "rejected": 0, "archived": 0}
    for fact in facts:
        if fact.status in status_counts:
            status_counts[fact.status] += 1
        else:
            status_counts[fact.status] = status_counts.get(fact.status, 0) + 1

    archived_characters = list(
        session.exec(
            select(SettingEntry).where(
                SettingEntry.project_id == project_id,
                SettingEntry.category == "character",
                SettingEntry.status == "archived",
            )
        ).all()
    )
    char_entries = list(
        session.exec(
            select(SettingEntry)
            .where(
                SettingEntry.project_id == project_id,
                SettingEntry.category == "character",
            )
            .order_by(SettingEntry.created_at.asc())
        ).all()
    )
    active_char_entries = [entry for entry in char_entries if entry.status != "archived"]
    states = list(
        session.exec(
            select(CharacterStateEvent)
            .where(CharacterStateEvent.project_id == project_id)
            .order_by(CharacterStateEvent.entry_id.asc(), CharacterStateEvent.chapter_no.asc())
        ).all()
    )
    states_by_entry: dict[str, list[CharacterStateEvent]] = {}
    for event in states:
        states_by_entry.setdefault(event.entry_id, []).append(event)

    overview = fact_service.build_continuity_overview(
        session, project_id, current_chapter_no=progress_chapter_no or None
    )

    rejected_facts = [fact for fact in facts if fact.status == "rejected"]

    recovered_groups: list[dict[str, Any]] = []
    for group in overview.get("foreshadows") or []:
        if group.get("status") != "recovered":
            continue
        fact_ids = [
            event.get("fact_id")
            for event in group.get("events") or []
            if event.get("fact_id")
        ]
        if not fact_ids:
            continue
        recovered_groups.append(
            {
                "key": group.get("key"),
                "title": group.get("title") or "未命名伏笔",
                "planted_chapter_no": group.get("planted_chapter_no"),
                "latest_chapter_no": group.get("latest_chapter_no"),
                "fact_ids": fact_ids,
                "event_count": len(fact_ids),
            }
        )

    threat_groups_map: dict[str, dict[str, Any]] = {}
    for fact in facts:
        if fact.entity_type != "threat" or fact.status != "confirmed":
            continue
        name = (fact.entity_name or fact.content or "未命名威胁").strip()
        key = f"threat:{name}"
        group = threat_groups_map.setdefault(
            key,
            {
                "key": key,
                "name": name,
                "fact_ids": [],
                "resolved": False,
                "latest_content": fact.content,
            },
        )
        group["fact_ids"].append(fact.id)
        group["latest_content"] = fact.content
        # facts 按创建时间升序，威胁是否已解决以最新一条已确认事实为准。
        group["resolved"] = _is_threat_resolved(fact)
    resolved_threat_groups = [
        {
            "key": group["key"],
            "name": group["name"],
            "fact_ids": group["fact_ids"],
            "event_count": len(group["fact_ids"]),
            "latest_content": group["latest_content"],
        }
        for group in threat_groups_map.values()
        if group["resolved"]
    ]

    inactive_characters: list[dict[str, Any]] = []
    for entry in active_char_entries:
        snapshots = states_by_entry.get(entry.id, [])
        effective = [item for item in snapshots if item.status != "flashback"]
        last_status = effective[-1].status if effective else entry.status
        last_chapter_no = (
            effective[-1].chapter_no if effective else entry.last_chapter_no
        )
        if last_status != "inactive":
            continue
        if last_chapter_no is None:
            continue
        if progress_chapter_no - int(last_chapter_no) < gap:
            continue
        inactive_characters.append(
            {
                "entry_id": entry.id,
                "name": entry.name,
                "last_chapter_no": last_chapter_no,
                "gap": progress_chapter_no - int(last_chapter_no),
                "summary": entry.summary or "",
            }
        )

    entity_count = int(overview.get("entity_count") or 0)
    active_foreshadows = sum(
        1
        for item in overview.get("foreshadows") or []
        if item.get("status") != "recovered"
    )
    active_threats = sum(
        1
        for group in threat_groups_map.values()
        if not group["resolved"]
    )
    return {
        "project_id": project_id,
        "progress_chapter_no": progress_chapter_no,
        "stale_gap": gap,
        "active": {
            "facts_confirmed": status_counts["confirmed"],
            "facts_proposed": status_counts["proposed"],
            "entities": entity_count,
            "open_foreshadows": active_foreshadows,
            "characters": len(active_char_entries),
            "threats": active_threats,
        },
        "archived": {
            "facts": status_counts["archived"],
            "characters": len(archived_characters),
            "facts_other_status": {
                key: value
                for key, value in status_counts.items()
                if key not in {"proposed", "confirmed", "rejected", "archived"} and value
            },
        },
        "candidates": {
            "rejected_facts": {
                "count": len(rejected_facts),
                "items": [
                    {
                        "id": fact.id,
                        "content": fact.content[:140],
                        "entity_name": fact.entity_name,
                        "chapter_id": fact.chapter_id,
                    }
                    for fact in rejected_facts[:30]
                ],
            },
            "recovered_foreshadows": {
                "count": len(recovered_groups),
                "event_count": sum(item["event_count"] for item in recovered_groups),
                "items": recovered_groups[:30],
            },
            "inactive_characters": {
                "count": len(inactive_characters),
                "items": inactive_characters[:30],
            },
            "resolved_threats": {
                "count": len(resolved_threat_groups),
                "event_count": sum(item["event_count"] for item in resolved_threat_groups),
                "items": resolved_threat_groups[:30],
            },
        },
        "total_actions": sum(
            [
                len(rejected_facts),
                len(recovered_groups),
                len(inactive_characters),
                len(resolved_threat_groups),
            ]
        ),
    }


def _archive_fact(fact: FactEvent, reason: str) -> None:
    payload = _payload_of(fact)
    now_iso = _utcnow().isoformat()
    payload.setdefault("archive_history", [])
    if isinstance(payload["archive_history"], list):
        payload["archive_history"].append({"from": fact.status, "reason": reason, "at": now_iso})
    payload["archived_at"] = now_iso
    payload["archive_reason"] = reason
    fact.payload_json = json.dumps(payload, ensure_ascii=False)
    fact.status = "archived"
    fact.confirmed_at = None


def apply_gc(
    session: Session,
    project_id: str,
    actions: list[str],
    *,
    stale_gap: int = DEFAULT_INACTIVE_GAP,
) -> dict[str, Any]:
    selected = {str(item).strip() for item in actions if str(item).strip()}
    unknown = selected - set(GC_ACTIONS)
    if unknown:
        raise ValueError(f"不支持的账本 GC 动作：{', '.join(sorted(unknown))}")
    if not selected:
        raise ValueError("请至少选择一项要归档的内容")

    preview = preview_gc(session, project_id, stale_gap=stale_gap)
    applied = {
        "rejected_facts": 0,
        "recovered_foreshadows": 0,
        "recovered_foreshadow_events": 0,
        "inactive_characters": 0,
        "resolved_threats": 0,
        "resolved_threat_events": 0,
    }

    if "rejected_facts" in selected:
        fact_ids = [item["id"] for item in preview["candidates"]["rejected_facts"]["items"]]
        for fact_id in fact_ids:
            fact = session.get(FactEvent, fact_id)
            if fact is not None and fact.status == "rejected":
                _archive_fact(fact, "rejected_fact")
                session.add(fact)
                applied["rejected_facts"] += 1

    if "recovered_foreshadows" in selected:
        for group in preview["candidates"]["recovered_foreshadows"]["items"]:
            archived_events = 0
            for fact_id in group.get("fact_ids") or []:
                fact = session.get(FactEvent, fact_id)
                if fact is not None and fact.status == "confirmed":
                    _archive_fact(fact, f"recovered_foreshadow:{group.get('key')}")
                    session.add(fact)
                    archived_events += 1
            if archived_events:
                applied["recovered_foreshadows"] += 1
                applied["recovered_foreshadow_events"] += archived_events

    if "resolved_threats" in selected:
        for group in preview["candidates"]["resolved_threats"]["items"]:
            archived_events = 0
            for fact_id in group.get("fact_ids") or []:
                fact = session.get(FactEvent, fact_id)
                if fact is not None and fact.status == "confirmed":
                    _archive_fact(fact, f"resolved_threat:{group.get('name')}")
                    session.add(fact)
                    archived_events += 1
            if archived_events:
                applied["resolved_threats"] += 1
                applied["resolved_threat_events"] += archived_events

    if "inactive_characters" in selected:
        for item in preview["candidates"]["inactive_characters"]["items"]:
            entry = session.get(SettingEntry, item["entry_id"])
            if entry is not None and entry.category == "character" and entry.status != "archived":
                entry.status = "archived"
                entry.updated_at = _utcnow()
                session.add(entry)
                applied["inactive_characters"] += 1

    session.commit()
    return {
        "applied": applied,
        "preview": preview_gc(session, project_id, stale_gap=stale_gap),
    }