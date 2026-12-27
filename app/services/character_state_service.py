from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from app.models import Chapter, ChapterVersion, CharacterStateEvent, SettingEntry

STATE_STATUSES = ["active", "inactive", "dead", "missing", "unknown", "flashback"]
STATE_LABELS = {
    "active": "在场",
    "inactive": "退场",
    "dead": "死亡",
    "missing": "失踪",
    "unknown": "未知",
    "flashback": "回忆/提及",
}
EFFECTIVE_STATUSES = ["active", "inactive", "dead", "missing", "unknown"]
SEVERITY_ORDER = {"warning": 0, "info": 1}


def state_label(status: str | None) -> str:
    return STATE_LABELS.get(status or "unknown", status or "未知")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _compact(text: str | None, limit: int) -> str:
    value = re.sub(r"\s+", " ", (text or "").strip())
    if len(value) <= limit:
        return value
    return value[: max(1, limit - 1)].rstrip() + "…"


def _chapter_maps(
    session: Session, project_id: str
) -> tuple[list[Chapter], dict[str, Chapter], dict[int, Chapter]]:
    chapters = list(
        session.exec(
            select(Chapter)
            .where(Chapter.project_id == project_id)
            .order_by(Chapter.chapter_no.asc())
        ).all()
    )
    return chapters, {item.id: item for item in chapters}, {item.chapter_no: item for item in chapters}


def _state_rows(
    session: Session, project_id: str
) -> dict[str, list[CharacterStateEvent]]:
    rows = list(
        session.exec(
            select(CharacterStateEvent)
            .where(CharacterStateEvent.project_id == project_id)
            .order_by(
                CharacterStateEvent.entry_id.asc(),
                CharacterStateEvent.chapter_no.asc(),
                CharacterStateEvent.created_at.asc(),
            )
        ).all()
    )
    grouped: dict[str, list[CharacterStateEvent]] = {}
    for row in rows:
        grouped.setdefault(row.entry_id, []).append(row)
    return grouped


def build_states_by_entry(
    session: Session, project_id: str
) -> dict[str, list[CharacterStateEvent]]:
    """供设定上下文注入复用：按角色分组、按章节升序的状态快照。"""
    return _state_rows(session, project_id)


def build_entry_state_context(
    states: list[CharacterStateEvent], chapter_no: int | None = None
) -> str:
    """生成单条角色随章状态说明，注入蓝图/正文/审稿上下文。"""
    if not states:
        return ""
    if chapter_no is not None:
        visible = [item for item in states if int(item.chapter_no) <= int(chapter_no)]
    else:
        visible = list(states)
    if not visible:
        return ""
    effective = [item for item in visible if item.status != "flashback"]
    parts: list[str] = []
    if effective:
        latest = effective[-1]
        head = f"随章状态：第 {latest.chapter_no} 章 {state_label(latest.status)}"
        if latest.location:
            head += f"（{_compact(latest.location, 30)}）"
        if len(effective) > 1:
            chain = " → ".join(
                f"第 {item.chapter_no} 章 {state_label(item.status)}"
                + (f"·{_compact(item.location, 14)}" if item.location else "")
                for item in effective[-3:]
            )
            head += f"；变化：{chain}"
        elif latest.summary:
            head += f"；说明：{_compact(latest.summary, 60)}"
        parts.append(head)
        if latest.status == "dead":
            parts.append("该角色已死亡，非回忆/幻觉/复活设定不得写成在场")
    else:
        latest = visible[-1]
        parts.append(f"第 {latest.chapter_no} 章仅标记为回忆/提及，未改变此前状态")

    if chapter_no is not None:
        flashback_here = next(
            (
                item
                for item in visible
                if item.chapter_no == chapter_no and item.status == "flashback"
            ),
            None,
        )
        if flashback_here is not None:
            parts.append(
                f"本章标注为回忆/提及（{_compact(flashback_here.summary, 40)}），不得当作当前生死/在场状态改变"
            )
    return "；".join(parts)


def _chapter_mention_text(
    session: Session,
    chapter: Chapter,
    cache: dict[str, str],
) -> str:
    if chapter.id in cache:
        return cache[chapter.id]
    versions = list(
        session.exec(
            select(ChapterVersion)
            .where(ChapterVersion.chapter_id == chapter.id)
            .order_by(ChapterVersion.version_no.desc())
        ).all()
    )
    content = ""
    if chapter.current_version_id:
        current = next((v for v in versions if v.id == chapter.current_version_id), None)
        if current is not None and (current.content_md or "").strip():
            content = current.content_md or ""
    if not content:
        for version in versions:
            if (version.content_md or "").strip():
                content = version.content_md or ""
                break
    text = "\n".join(
        part
        for part in (
            chapter.title or "",
            chapter.summary or "",
            chapter.recap or "",
            chapter.blueprint_json or "",
            content,
        )
        if part
    )
    cache[chapter.id] = text
    return text


def _transition_label(
    prev_status: str | None,
    prev_location: str | None,
    status: str,
    location: str | None,
) -> str:
    if status == "flashback":
        return "回忆 / 提及（不改变当前状态）"
    if prev_status is None:
        return "首次状态记录"
    if prev_status != status:
        if prev_status == "dead" and status == "active":
            return "死后复现（待核对）"
        if status == "dead":
            return "转为死亡"
        if status == "missing":
            return "转为失踪"
        if status == "inactive":
            return "退场"
        if status == "active":
            if prev_status == "inactive":
                return "重新登场"
            if prev_status == "missing":
                return "重新现身"
            return "回到在场"
        return f"{state_label(prev_status)} → {state_label(status)}"
    if (prev_location or "") != (location or ""):
        return "地点变化"
    return "状态延续"


def build_character_snapshot(
    session: Session,
    project_id: str,
    entry: SettingEntry,
    snapshots: list[CharacterStateEvent],
    chapters: list[Chapter],
    chapter_by_id: dict[str, Chapter],
    chapter_by_no: dict[int, Chapter],
    mention_cache: dict[str, str],
) -> dict[str, Any]:
    warnings: list[dict[str, Any]] = []
    states_out: list[dict[str, Any]] = []
    prev_status: str | None = None
    prev_location: str | None = None
    dead_chapter: int | None = None
    exited_chapter: int | None = None
    last_effective: CharacterStateEvent | None = None
    recorded_chapters: set[int] = set()
    flashback_chapters: set[int] = set()

    for snap in sorted(snapshots, key=lambda item: (item.chapter_no, item.created_at)):
        chapter = chapter_by_id.get(snap.chapter_id or "") or chapter_by_no.get(snap.chapter_no)
        chapter_title = chapter.title if chapter and chapter.title else None
        chapter_id = chapter.id if chapter is not None else snap.chapter_id
        recorded_chapters.add(snap.chapter_no)
        if snap.status == "flashback":
            flashback_chapters.add(snap.chapter_no)

        conflict_reason: str | None = None
        is_conflict = False
        if snap.status == "flashback":
            transition = _transition_label(prev_status, prev_location, snap.status, snap.location)
        else:
            transition = _transition_label(prev_status, prev_location, snap.status, snap.location)
            if dead_chapter is not None and snap.status in {"active", "inactive", "missing"}:
                conflict_reason = (
                    f"第 {dead_chapter} 章已标记死亡，第 {snap.chapter_no} 章又记录为"
                    f"「{state_label(snap.status)}」；如非假死/复活，请核对是否写崩。"
                )
                warnings.append(
                    {
                        "type": "after_death",
                        "severity": "warning",
                        "chapter_no": snap.chapter_no,
                        "chapter_id": chapter_id,
                        "chapters": [snap.chapter_no],
                        "message": conflict_reason,
                    }
                )
                is_conflict = True
            elif (
                exited_chapter is not None
                and snap.status == "active"
                and (dead_chapter is None or dead_chapter > exited_chapter)
            ):
                info_message = (
                    f"第 {exited_chapter} 章已退场，第 {snap.chapter_no} 章重新在场；"
                    "如为剧情回归请保留，否则请核对。"
                )
                warnings.append(
                    {
                        "type": "after_exit",
                        "severity": "info",
                        "chapter_no": snap.chapter_no,
                        "chapter_id": chapter_id,
                        "chapters": [snap.chapter_no],
                        "message": info_message,
                    }
                )
            if snap.status == "dead" and dead_chapter is None:
                dead_chapter = snap.chapter_no
            if snap.status == "inactive" and exited_chapter is None and dead_chapter is None:
                exited_chapter = snap.chapter_no
            last_effective = snap

        states_out.append(
            {
                "id": snap.id,
                "entry_id": snap.entry_id,
                "chapter_id": chapter_id,
                "chapter_no": snap.chapter_no,
                "chapter_title": chapter_title,
                "status": snap.status,
                "status_label": state_label(snap.status),
                "location": snap.location,
                "summary": snap.summary,
                "transition_label": transition,
                "is_conflict": is_conflict,
                "conflict_reason": conflict_reason,
                "created_at": snap.created_at.isoformat() if snap.created_at else None,
                "updated_at": snap.updated_at.isoformat() if snap.updated_at else None,
            }
        )
        if snap.status != "flashback":
            prev_status = snap.status
            prev_location = snap.location

    # 死亡后正文/摘要仍被提到：提示核对是否写活，跳过已登记回忆/提及的章节。
    if dead_chapter is not None and entry.name:
        mention_chapters: list[int] = []
        for chapter in chapters:
            if chapter.chapter_no <= dead_chapter:
                continue
            if chapter.chapter_no in recorded_chapters or chapter.chapter_no in flashback_chapters:
                continue
            if entry.name in _chapter_mention_text(session, chapter, mention_cache):
                mention_chapters.append(chapter.chapter_no)
        if mention_chapters:
            labels = "、".join(f"第 {no} 章" for no in mention_chapters[:5])
            suffix = (
                f" 等共 {len(mention_chapters)} 章" if len(mention_chapters) > 5 else ""
            )
            first_chapter = chapter_by_no.get(mention_chapters[0])
            warnings.append(
                {
                    "type": "post_death_mention",
                    "severity": "warning",
                    "chapter_no": mention_chapters[0],
                    "chapter_id": first_chapter.id if first_chapter is not None else None,
                    "chapters": mention_chapters,
                    "message": (
                        f"{entry.name} 已在第 {dead_chapter} 章标记死亡，但{labels}{suffix}"
                        "的标题/摘要/正文仍提到该角色；如非回忆或他人转述，请检查是否写崩。"
                    ),
                }
            )

    warnings.sort(
        key=lambda item: (
            SEVERITY_ORDER.get(item["severity"], 9),
            item.get("chapter_no") or 0,
        )
    )
    for warning in warnings:
        for state in states_out:
            if state["chapter_no"] == warning.get("chapter_no"):
                state["conflict_reason"] = state["conflict_reason"] or warning["message"]
                if warning["severity"] == "warning":
                    state["is_conflict"] = True
                break

    current_status = last_effective.status if last_effective is not None else entry.status
    current_location = last_effective.location if last_effective is not None else None
    current_summary = (
        last_effective.summary
        if last_effective is not None
        else (entry.summary or entry.details or "")
    )
    latest_state = states_out[-1] if states_out else None
    critical_warnings = [item for item in warnings if item["severity"] == "warning"]
    info_warnings = [item for item in warnings if item["severity"] == "info"]
    first_state_chapter = states_out[0]["chapter_no"] if states_out else None
    latest_effective = states_out[-1] if states_out else None
    for state in reversed(states_out):
        if state["status"] != "flashback":
            latest_effective = state
            break
    return {
        "id": entry.id,
        "project_id": entry.project_id,
        "name": entry.name,
        "role": entry.role,
        "tags": _parse_tags(entry.tags_json),
        "summary": entry.summary,
        "base_status": entry.status,
        "base_status_label": state_label(entry.status),
        "current_status": current_status,
        "current_status_label": state_label(current_status),
        "current_location": current_location,
        "current_summary": current_summary,
        "first_chapter_no": entry.first_chapter_no,
        "last_chapter_no": entry.last_chapter_no,
        "first_state_chapter_no": first_state_chapter,
        "latest_chapter_no": latest_state["chapter_no"] if latest_state else None,
        "latest_chapter_title": latest_state["chapter_title"] if latest_state else None,
        "latest_effective_chapter_no": (
            latest_effective["chapter_no"] if latest_effective else None
        ),
        "latest_effective_status": (
            latest_effective["status"] if latest_effective else None
        ),
        "state_count": len(states_out),
        "states": states_out,
        "warnings": warnings,
        "warning_count": len(critical_warnings),
        "info_count": len(info_warnings),
        "has_warning": bool(critical_warnings),
    }


def _parse_tags(tags_json: str | None) -> list[str]:
    import json

    try:
        data = json.loads(tags_json or "[]")
    except (TypeError, ValueError):
        return []
    return [str(item) for item in data if str(item).strip()][:20] if isinstance(data, list) else []


def build_character_state_stats(session: Session, project_id: str) -> dict[str, Any]:
    tracker = build_character_state_tracker(session, project_id)
    return tracker["stats"]


def build_character_state_tracker(
    session: Session, project_id: str
) -> dict[str, Any]:
    all_entries = list(
        session.exec(
            select(SettingEntry)
            .where(
                SettingEntry.project_id == project_id,
                SettingEntry.category == "character",
            )
            .order_by(SettingEntry.created_at.asc())
        ).all()
    )
    archived_entries = [entry for entry in all_entries if entry.status == "archived"]
    entries = [entry for entry in all_entries if entry.status != "archived"]
    chapters, chapter_by_id, chapter_by_no = _chapter_maps(session, project_id)
    grouped = _state_rows(session, project_id)
    mention_cache: dict[str, str] = {}
    characters: list[dict[str, Any]] = []
    global_warnings: list[dict[str, Any]] = []

    for entry in entries:
        snapshots = grouped.get(entry.id, [])
        data = build_character_snapshot(
            session,
            project_id,
            entry,
            snapshots,
            chapters,
            chapter_by_id,
            chapter_by_no,
            mention_cache,
        )
        characters.append(data)
        for warning in data["warnings"]:
            chapter = chapter_by_no.get(warning.get("chapter_no") or 0)
            global_warnings.append(
                {
                    "character_id": entry.id,
                    "character_name": entry.name,
                    "type": warning["type"],
                    "severity": warning["severity"],
                    "chapter_no": warning.get("chapter_no"),
                    "chapter_id": warning.get("chapter_id") or (chapter.id if chapter else None),
                    "chapters": warning.get("chapters", []),
                    "message": warning["message"],
                }
            )

    global_warnings.sort(
        key=lambda item: (
            SEVERITY_ORDER.get(item["severity"], 9),
            -(item.get("chapter_no") or 0),
            item.get("character_name") or "",
        )
    )
    active_count = sum(1 for item in characters if item["current_status"] == "active")
    dead_count = sum(1 for item in characters if item["current_status"] == "dead")
    missing_count = sum(1 for item in characters if item["current_status"] == "missing")
    exited_count = sum(1 for item in characters if item["current_status"] == "inactive")
    unknown_count = sum(
        1 for item in characters if item["current_status"] not in {"active", "dead", "missing", "inactive"}
    )
    tracked_count = sum(1 for item in characters if item["state_count"] > 0)
    warning_chars = [item for item in characters if item["has_warning"]]
    progress_chapter_no = max(
        (chapter.chapter_no for chapter in chapters if int(chapter.word_count or 0) > 0),
        default=0,
    )
    return {
        "progress_chapter_no": progress_chapter_no,
        "stats": {
            "character_count": len(characters),
            "archived_count": len(archived_entries),
            "tracked_count": tracked_count,
            "untracked_count": len(characters) - tracked_count,
            "active_count": active_count,
            "dead_count": dead_count,
            "missing_count": missing_count,
            "exited_count": exited_count,
            "unknown_count": unknown_count,
            "warning_count": len(warning_chars),
            "conflict_count": sum(item["warning_count"] for item in characters),
            "info_count": sum(item["info_count"] for item in characters),
        },
        "characters": characters,
        "warnings": global_warnings,
    }


def _validate_status(status: str | None) -> str:
    value = (status or "").strip()
    if value not in STATE_STATUSES:
        raise ValueError("角色状态只能是 active / inactive / dead / missing / unknown / flashback")
    return value


def _validate_summary(summary: str | None) -> str:
    value = (summary or "").strip()
    if not value:
        raise ValueError("状态说明不能为空")
    if len(value) > 4000:
        raise ValueError("状态说明不能超过 4000 字")
    return value


def _validate_location(location: str | None) -> str | None:
    value = (location or "").strip()
    if len(value) > 200:
        raise ValueError("所在地点不能超过 200 字")
    return value or None


def _resolve_chapter(
    session: Session,
    project_id: str,
    chapter_id: str | None,
    chapter_no: int | None,
) -> tuple[str | None, int]:
    if chapter_id:
        chapter = session.get(Chapter, chapter_id)
        if chapter is None or chapter.project_id != project_id:
            raise ValueError("章节不存在或不属于当前项目")
        if chapter_no is not None and int(chapter_no) != int(chapter.chapter_no):
            raise ValueError("章节编号与所选章节不一致")
        return chapter.id, int(chapter.chapter_no)
    if chapter_no is None:
        raise ValueError("请选择状态记录发生在哪一章")
    value = int(chapter_no)
    if value < 1 or value > 10000:
        raise ValueError("章节编号必须在 1 到 10000 之间")
    chapter = session.exec(
        select(Chapter).where(
            Chapter.project_id == project_id,
            Chapter.chapter_no == value,
        )
    ).first()
    return (chapter.id if chapter is not None else None), value


def _require_character(session: Session, project_id: str, entry_id: str) -> SettingEntry:
    entry = session.get(SettingEntry, entry_id)
    if entry is None or entry.project_id != project_id:
        raise ValueError("角色设定不存在或不属于当前项目")
    if entry.category != "character":
        raise ValueError("只有「人物」分类的设定可以记录随章状态")
    return entry


def _check_duplicate_chapter(
    session: Session,
    entry_id: str,
    chapter_no: int,
    exclude_id: str | None = None,
) -> None:
    existing = session.exec(
        select(CharacterStateEvent).where(
            CharacterStateEvent.entry_id == entry_id,
            CharacterStateEvent.chapter_no == chapter_no,
        )
    ).all()
    for item in existing:
        if item.id != exclude_id:
            raise ValueError(f"该角色在第 {chapter_no} 章已有状态记录，请直接编辑原记录")


def _sync_entry_status(session: Session, entry: SettingEntry) -> None:
    states = list(
        session.exec(
            select(CharacterStateEvent)
            .where(CharacterStateEvent.entry_id == entry.id)
            .order_by(CharacterStateEvent.chapter_no.asc(), CharacterStateEvent.created_at.asc())
        ).all()
    )
    effective = [item for item in states if item.status != "flashback"]
    if not effective:
        return
    entry.status = effective[-1].status
    entry.updated_at = _now()
    session.add(entry)
    session.commit()


def create_state_event(
    session: Session,
    project_id: str,
    *,
    entry_id: str,
    status: str,
    summary: str,
    chapter_id: str | None = None,
    chapter_no: int | None = None,
    location: str | None = None,
) -> CharacterStateEvent:
    entry = _require_character(session, project_id, entry_id)
    resolved_chapter_id, resolved_chapter_no = _resolve_chapter(
        session, project_id, chapter_id, chapter_no
    )
    status_value = _validate_status(status)
    summary_value = _validate_summary(summary)
    location_value = _validate_location(location)
    _check_duplicate_chapter(session, entry.id, resolved_chapter_no)
    event = CharacterStateEvent(
        project_id=project_id,
        entry_id=entry.id,
        chapter_id=resolved_chapter_id,
        chapter_no=resolved_chapter_no,
        status=status_value,
        location=location_value,
        summary=summary_value,
    )
    session.add(event)
    session.commit()
    session.refresh(event)
    _sync_entry_status(session, entry)
    return event


def update_state_event(
    session: Session,
    state_id: str,
    *,
    provided: set[str],
    chapter_id: str | None = None,
    chapter_no: int | None = None,
    status: str | None = None,
    summary: str | None = None,
    location: str | None = None,
) -> CharacterStateEvent:
    event = session.get(CharacterStateEvent, state_id)
    if event is None:
        raise LookupError("角色状态记录不存在")
    entry = session.get(SettingEntry, event.entry_id)
    if entry is None or entry.category != "character":
        raise ValueError("对应的人物设定已不存在或分类已改变")

    if "chapter_id" in provided or "chapter_no" in provided:
        if "chapter_id" in provided:
            candidate_chapter_id = chapter_id
            candidate_chapter_no = chapter_no if "chapter_no" in provided else None
        else:
            candidate_chapter_id = None
            candidate_chapter_no = chapter_no if "chapter_no" in provided else event.chapter_no
        resolved_chapter_id, resolved_chapter_no = _resolve_chapter(
            session, event.project_id, candidate_chapter_id, candidate_chapter_no
        )
        _check_duplicate_chapter(session, event.entry_id, resolved_chapter_no, exclude_id=event.id)
        event.chapter_id = resolved_chapter_id
        event.chapter_no = resolved_chapter_no

    if "status" in provided:
        event.status = _validate_status(status)
    if "summary" in provided:
        event.summary = _validate_summary(summary)
    if "location" in provided:
        event.location = _validate_location(location)
    event.updated_at = _now()
    session.add(event)
    session.commit()
    session.refresh(event)
    _sync_entry_status(session, entry)
    return event


def delete_state_event(session: Session, state_id: str) -> None:
    event = session.get(CharacterStateEvent, state_id)
    if event is None:
        raise LookupError("角色状态记录不存在")
    entry = session.get(SettingEntry, event.entry_id)
    session.delete(event)
    session.commit()
    if entry is not None and entry.category == "character":
        _sync_entry_status(session, entry)