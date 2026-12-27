from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from app.models import (
    Chapter,
    ChapterVersion,
    ConsistencyDismissal,
    FactEvent,
    SettingEntry,
    SettingRelationship,
)
from app.services.character_state_service import build_character_state_tracker
from app.services.fact_service import build_foreshadow_tracker
from app.services.setting_service import CATEGORY_LABELS

CATEGORY_ORDER = ["character", "foreshadow", "setting", "structure", "fact"]
CATEGORY_LABELS_CONSISTENCY = {
    "character": "角色状态",
    "foreshadow": "伏笔追踪",
    "setting": "设定资料",
    "structure": "章节结构",
    "fact": "事实账本",
}
CATEGORY_ACTIONS = {
    "character": "characters",
    "foreshadow": "foreshadows",
    "setting": "settings",
    "structure": "structure",
    "fact": "facts",
}
SEVERITY_ORDER = {"warning": 0, "info": 1}
CHECK_RULES = [
    {"key": "character_state_transition", "category": "character", "label": "角色死亡后复出 / 退场后回归"},
    {"key": "character_post_death_mention", "category": "character", "label": "角色死亡后章节仍被提到"},
    {"key": "character_status_sync", "category": "character", "label": "人物设定状态与随章状态一致"},
    {"key": "character_state_chapter", "category": "character", "label": "随章状态绑定章节有效"},
    {"key": "foreshadow_lifecycle", "category": "foreshadow", "label": "伏笔埋设 / 推进 / 回收记录完整"},
    {"key": "foreshadow_stale", "category": "foreshadow", "label": "长期未推进的伏笔有提醒"},
    {"key": "setting_duplicates", "category": "setting", "label": "同分类设定不重名"},
    {"key": "setting_chapter_range", "category": "setting", "label": "角色登场与退场章节顺序正确"},
    {"key": "setting_relationships", "category": "setting", "label": "关系网两端引用有效"},
    {"key": "chapter_numbering", "category": "structure", "label": "章节编号连续"},
    {"key": "chapter_version", "category": "structure", "label": "已写章节有可用正文版本"},
    {"key": "fact_chapters", "category": "fact", "label": "事实账本绑定章节有效"},
]
CHECK_LABELS = {item["key"]: item["label"] for item in CHECK_RULES}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _compact(text: str | None, limit: int = 180) -> str:
    value = re.sub(r"\s+", " ", (text or "").strip())
    if len(value) <= limit:
        return value
    return value[: max(1, limit - 1)].rstrip() + "…"


def _normalize_name(name: str | None) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).casefold()


def _chapter_ranges(numbers: list[int]) -> str:
    if not numbers:
        return ""
    nums = sorted(set(numbers))
    parts: list[str] = []
    start = prev = nums[0]
    for number in nums[1:]:
        if number == prev + 1:
            prev = number
            continue
        parts.append(f"第 {start} 章" if start == prev else f"第 {start}–{prev} 章")
        start = prev = number
    parts.append(f"第 {start} 章" if start == prev else f"第 {start}–{prev} 章")
    return "、".join(parts)


def _make_issue(
    *,
    key: str,
    category: str,
    check_key: str,
    type: str,
    type_label: str,
    severity: str,
    title: str,
    message: str,
    suggestion: str,
    chapter_id: str | None = None,
    chapter_no: int | None = None,
    chapters: list[int] | None = None,
    entry_id: str | None = None,
    foreshadow_key: str | None = None,
    fact_id: str | None = None,
) -> dict[str, Any]:
    return {
        "key": key[:300],
        "category": category,
        "category_label": CATEGORY_LABELS_CONSISTENCY.get(category, category),
        "action": CATEGORY_ACTIONS.get(category, "overview"),
        "check_key": check_key,
        "check_label": CHECK_LABELS.get(check_key, check_key),
        "type": type,
        "type_label": type_label,
        "severity": severity,
        "title": title,
        "message": message,
        "suggestion": suggestion,
        "chapter_id": chapter_id,
        "chapter_no": chapter_no,
        "chapters": chapters or [],
        "entry_id": entry_id,
        "foreshadow_key": foreshadow_key,
        "fact_id": fact_id,
        "dismissed": False,
        "dismissal_note": None,
        "dismissed_at": None,
    }


def _collect_character_issues(
    session: Session,
    project_id: str,
    chapters: list[Chapter],
    chapter_by_id: dict[str, Chapter],
    chapter_by_no: dict[int, Chapter],
) -> list[dict[str, Any]]:
    tracker = build_character_state_tracker(session, project_id)
    issues: list[dict[str, Any]] = []
    for character in tracker.get("characters") or []:
        name = character.get("name") or "未命名角色"
        entry_id = character.get("id")
        for warning in character.get("warnings") or []:
            warning_type = warning.get("type")
            severity = warning.get("severity") or "warning"
            chapter_no = warning.get("chapter_no")
            chapter_id = warning.get("chapter_id")
            message = warning.get("message") or ""
            if warning_type == "after_death":
                issues.append(
                    _make_issue(
                        key=f"character:after_death:{name}:{chapter_no}",
                        category="character",
                        check_key="character_state_transition",
                        type="after_death",
                        type_label="死后复出",
                        severity="warning",
                        title=f"「{name}」死亡后又在第 {chapter_no} 章有新的在场状态",
                        message=message,
                        suggestion="如果是假死、复活或设定反转，请在状态说明里写清楚并保留这条记录；否则把这一章的状态改回退场或死亡，或补记前面的死亡章节。",
                        chapter_id=chapter_id,
                        chapter_no=chapter_no,
                        chapters=warning.get("chapters") or [],
                        entry_id=entry_id,
                    )
                )
            elif warning_type == "post_death_mention":
                issues.append(
                    _make_issue(
                        key=f"character:post_death_mention:{name}:{chapter_no}",
                        category="character",
                        check_key="character_post_death_mention",
                        type="post_death_mention",
                        type_label="死后仍被提到",
                        severity="warning",
                        title=f"「{name}」死亡后，第 {chapter_no} 章仍被提到",
                        message=message,
                        suggestion="如果只是回忆或他人转述，给相关章节补记“回忆/提及”；否则检查正文、摘要或蓝图是否把已死亡角色写活了。",
                        chapter_id=chapter_id,
                        chapter_no=chapter_no,
                        chapters=warning.get("chapters") or [],
                        entry_id=entry_id,
                    )
                )
            elif warning_type == "after_exit":
                issues.append(
                    _make_issue(
                        key=f"character:after_exit:{name}:{chapter_no}",
                        category="character",
                        check_key="character_state_transition",
                        type="after_exit",
                        type_label="退场后回归",
                        severity="info",
                        title=f"「{name}」退场后在第 {chapter_no} 章重新在场",
                        message=message,
                        suggestion="如果角色按剧情回归，可以忽略这条提醒；否则核对退场与重新登场的章节记录。",
                        chapter_id=chapter_id,
                        chapter_no=chapter_no,
                        chapters=warning.get("chapters") or [],
                        entry_id=entry_id,
                    )
                )

        latest_effective_status = character.get("latest_effective_status")
        latest_effective_chapter_no = character.get("latest_effective_chapter_no")
        base_status = character.get("base_status")
        if (
            latest_effective_status
            and latest_effective_chapter_no is not None
            and base_status
            and base_status != latest_effective_status
        ):
            state = next(
                (
                    item
                    for item in reversed(character.get("states") or [])
                    if item.get("chapter_no") == latest_effective_chapter_no
                    and item.get("status") != "flashback"
                ),
                None,
            )
            state_chapter = (
                chapter_by_id.get((state or {}).get("chapter_id") or "")
                or chapter_by_no.get(latest_effective_chapter_no)
            )
            issues.append(
                _make_issue(
                    key=f"character:status_mismatch:{name}:{latest_effective_chapter_no}",
                    category="character",
                    check_key="character_status_sync",
                    type="status_mismatch",
                    type_label="状态不同步",
                    severity="warning",
                    title=f"「{name}」人物设定状态与随章状态不一致",
                    message=(
                        f"人物设定里当前状态是「{character.get('base_status_label') or base_status}」，"
                        f"但第 {latest_effective_chapter_no} 章的随章状态是"
                        f"「{character.get('current_status_label') or latest_effective_status}」。"
                    ),
                    suggestion="打开角色状态页，编辑并保存一次最新状态记录，人物设定会自动同步；或者在设定资料里手动把状态改成一致。",
                    chapter_id=state_chapter.id if state_chapter is not None else None,
                    chapter_no=latest_effective_chapter_no,
                    entry_id=entry_id,
                )
            )

        for state in character.get("states") or []:
            chapter_no = state.get("chapter_no")
            state_chapter_id = state.get("chapter_id")
            bound = chapter_by_id.get(state_chapter_id or "")
            by_no = chapter_by_no.get(chapter_no)
            if by_no is not None and (bound is None or bound.id == by_no.id):
                continue
            if bound is not None and bound.chapter_no == chapter_no:
                continue
            if bound is not None and bound.chapter_no != chapter_no:
                reason = (
                    f"角色状态记录写的是第 {chapter_no} 章，但绑定的章节实际是第 {bound.chapter_no} 章"
                    f"《{bound.title or '未命名'}》。"
                )
            elif state_chapter_id and bound is None:
                reason = f"角色状态绑定的章节已不存在，记录仍保留第 {chapter_no} 章的旧章号。"
            else:
                reason = f"角色状态记录指向第 {chapter_no} 章，但结构管理里找不到这一章（可能章节被删除或合并）。"
            issues.append(
                _make_issue(
                    key=f"character:orphan_state_chapter:{name}:{chapter_no}",
                    category="character",
                    check_key="character_state_chapter",
                    type="orphan_state_chapter",
                    type_label="状态章节失效",
                    severity="warning",
                    title=f"「{name}」第 {chapter_no} 章的状态记录找不到对应章节",
                    message=reason,
                    suggestion="打开角色状态页编辑这条记录，重新选择发生的章节；如果只是旧记录，也可以直接删除。",
                    chapter_id=bound.id if bound is not None else None,
                    chapter_no=chapter_no,
                    entry_id=entry_id,
                )
            )
    return issues


def _collect_foreshadow_issues(
    session: Session,
    project_id: str,
    chapter_by_no: dict[int, Chapter],
) -> list[dict[str, Any]]:
    tracker = build_foreshadow_tracker(session, project_id)
    progress = tracker.get("progress_chapter_no") or 0
    issues: list[dict[str, Any]] = []
    for item in tracker.get("foreshadows") or []:
        key = item.get("key") or item.get("title") or "unknown"
        title = item.get("title") or "未命名伏笔"
        latest_no = item.get("latest_chapter_no") or item.get("planted_chapter_no")
        latest_chapter = chapter_by_no.get(latest_no) if latest_no else None
        events = item.get("events") or []
        has_plant = any(event.get("operation") == "plant" for event in events)
        if events and not has_plant:
            first_event = events[0]
            first_no = first_event.get("chapter_no")
            first_chapter = chapter_by_no.get(first_no) if first_no else None
            issues.append(
                _make_issue(
                    key=f"foreshadow:missing_plant:{key}",
                    category="foreshadow",
                    check_key="foreshadow_lifecycle",
                    type="missing_plant",
                    type_label="缺少埋设记录",
                    severity="warning",
                    title=f"伏笔「{_compact(title, 60)}」没有埋设记录",
                    message=(
                        f"这条伏笔只有推进或回收记录，最早一条在第 {first_no} 章"
                        if first_no
                        else "这条伏笔只有推进或回收记录，没有绑定埋设章节"
                    )
                    + "，回头查不到它是从哪一章开始埋下的。",
                    suggestion="打开伏笔追踪，补记一条“埋设”记录，或确认这是否是误录。",
                    chapter_id=first_chapter.id if first_chapter is not None else None,
                    chapter_no=first_no,
                    foreshadow_key=item.get("key"),
                )
            )
        if item.get("needs_reminder") and item.get("status") != "recovered":
            reason = item.get("reminder_reason") or "长期未推进"
            issues.append(
                _make_issue(
                    key=f"foreshadow:stale:{key}",
                    category="foreshadow",
                    check_key="foreshadow_stale",
                    type="foreshadow_stale",
                    type_label="长期未推进",
                    severity="warning",
                    title=f"伏笔「{_compact(title, 60)}」{reason}",
                    message=(
                        f"目前正文已推进到第 {progress} 章，这条伏笔{reason}（最近记录在第 "
                        f"{latest_no if latest_no is not None else '未知'} 章）。"
                    ),
                    suggestion="如果后续章节已经推进或回收，打开伏笔追踪补记；如果暂时搁置，可以先忽略这条提醒。",
                    chapter_id=latest_chapter.id if latest_chapter is not None else None,
                    chapter_no=latest_no,
                    foreshadow_key=item.get("key"),
                )
            )
    return issues


def _collect_setting_issues(
    session: Session,
    project_id: str,
) -> list[dict[str, Any]]:
    entries = list(
        session.exec(
            select(SettingEntry)
            .where(SettingEntry.project_id == project_id)
            .order_by(SettingEntry.created_at.asc())
        ).all()
    )
    relationships = list(
        session.exec(
            select(SettingRelationship)
            .where(SettingRelationship.project_id == project_id)
            .order_by(SettingRelationship.created_at.asc())
        ).all()
    )
    entry_by_id = {entry.id: entry for entry in entries}
    issues: list[dict[str, Any]] = []

    grouped: dict[tuple[str, str], list[SettingEntry]] = {}
    for entry in entries:
        normalized = _normalize_name(entry.name)
        if normalized:
            grouped.setdefault((entry.category, normalized), []).append(entry)
    for (category, normalized), group in grouped.items():
        if len(group) <= 1:
            continue
        category_label = CATEGORY_LABELS.get(category, category)
        names = "、".join(f"「{_compact(entry.name, 30)}」" for entry in group[:4])
        issues.append(
            _make_issue(
                key=f"setting:duplicate_name:{category}:{normalized}",
                category="setting",
                check_key="setting_duplicates",
                type="duplicate_name",
                type_label="设定重名",
                severity="warning",
                title=f"{category_label}里有 {len(group)} 条同名设定{names}",
                message=f"同一分类下重复出现 {len(group)} 条「{group[0].name}」，写正文和 AI 引用时容易混淆对象。",
                suggestion="打开设定资料，把重复条目的名称改得可区分（例如加上身份或地点），或合并重复内容。",
                entry_id=group[0].id,
            )
        )

    for entry in entries:
        if entry.category != "character":
            continue
        first_no = entry.first_chapter_no
        last_no = entry.last_chapter_no
        if first_no is not None and last_no is not None and first_no > last_no:
            issues.append(
                _make_issue(
                    key=f"setting:chapter_range:{entry.id}",
                    category="setting",
                    check_key="setting_chapter_range",
                    type="invalid_chapter_range",
                    type_label="章节范围反了",
                    severity="warning",
                    title=f"「{entry.name}」的登场章节晚于退场章节",
                    message=f"设定里首次登场是第 {first_no} 章，退场是第 {last_no} 章，时间顺序反了。",
                    suggestion="打开设定资料，把首次登场和退场章节改成正确顺序；如果角色后面还会回归，退场章节可以留空或改记随章状态。",
                    entry_id=entry.id,
                )
            )

    for relationship in relationships:
        source = entry_by_id.get(relationship.source_id)
        target = entry_by_id.get(relationship.target_id)
        if source is None or target is None:
            issues.append(
                _make_issue(
                    key=f"setting:dangling_relation:{relationship.id}",
                    category="setting",
                    check_key="setting_relationships",
                    type="dangling_relation",
                    type_label="关系引用失效",
                    severity="warning",
                    title=f"关系「{_compact(relationship.relation_type, 30)}」指向不存在的设定",
                    message=(
                        "这条关系的一端或两端在设定资料里已经找不到："
                        f"起点 {'存在' if source else '缺失'}，终点 {'存在' if target else '缺失'}。"
                    ),
                    suggestion="打开设定资料的关系网，删除这条失效关系，或重新选择两端的设定条目。",
                )
            )
        elif source.id == target.id:
            issues.append(
                _make_issue(
                    key=f"setting:self_relation:{source.id}:{_compact(relationship.relation_type, 30)}",
                    category="setting",
                    check_key="setting_relationships",
                    type="self_relation",
                    type_label="关系指向自己",
                    severity="info",
                    title=f"关系把「{source.name}」指向了自己",
                    message=f"关系类型是「{relationship.relation_type}」，两端都是「{source.name}」。如果这是特殊设定可以忽略；否则可能是选错了对象。",
                    suggestion="打开设定资料的关系网，检查这条关系的起点和终点是否选错。",
                    entry_id=source.id,
                )
            )
    return issues


def _content_version_available(
    chapter: Chapter,
    versions_by_chapter: dict[str, list[ChapterVersion]],
) -> bool:
    versions = versions_by_chapter.get(chapter.id, [])
    if chapter.current_version_id:
        current = next((item for item in versions if item.id == chapter.current_version_id), None)
        if current is not None and (current.content_md or "").strip():
            return True
    return any((item.content_md or "").strip() for item in versions)


def _collect_structure_and_fact_issues(
    session: Session,
    project_id: str,
    chapters: list[Chapter],
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    chapter_ids = {chapter.id for chapter in chapters}
    chapter_by_id = {chapter.id: chapter for chapter in chapters}

    if chapters:
        numbers = sorted({int(chapter.chapter_no) for chapter in chapters if chapter.chapter_no})
        max_no = max(numbers) if numbers else 0
        existing = set(numbers)
        missing = [number for number in range(1, max_no + 1) if number not in existing]
        if missing:
            ranges = _chapter_ranges(missing)
            digest = hashlib.sha1(",".join(str(n) for n in missing).encode("utf-8")).hexdigest()[:10]
            issues.append(
                _make_issue(
                    key=f"structure:chapter_gaps:{digest}",
                    category="structure",
                    check_key="chapter_numbering",
                    type="chapter_gaps",
                    type_label="章节编号跳号",
                    severity="info",
                    title=f"章节编号不连续：缺少{ranges}",
                    message=(
                        f"当前章节编号最大到第 {max_no} 章，中间缺少{ranges}。"
                        "如果是删除或合并章节造成的，可以忽略；如果是误删，请到结构管理补回。"
                    ),
                    suggestion="如果是有意删除或合并，点“忽略”即可；否则进入结构管理检查章节编号。",
                    chapters=missing,
                )
            )

        version_rows = list(
            session.exec(
                select(ChapterVersion)
                .where(ChapterVersion.chapter_id.in_(list(chapter_ids)))
                .order_by(ChapterVersion.chapter_id.asc(), ChapterVersion.version_no.desc())
            ).all()
        ) if chapter_ids else []
        versions_by_chapter: dict[str, list[ChapterVersion]] = {}
        for version in version_rows:
            versions_by_chapter.setdefault(version.chapter_id, []).append(version)
        for chapter in chapters:
            if int(chapter.word_count or 0) <= 0:
                continue
            if _content_version_available(chapter, versions_by_chapter):
                continue
            issues.append(
                _make_issue(
                    key=f"structure:missing_version:{chapter.chapter_no}",
                    category="structure",
                    check_key="chapter_version",
                    type="missing_version",
                    type_label="正文版本缺失",
                    severity="warning",
                    title=f"第 {chapter.chapter_no} 章标记已写，但找不到正文版本",
                    message=(
                        f"第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》记录为已写 "
                        f"{chapter.word_count} 字，但版本库里没有可用的正文内容，导出和审稿可能拿不到稿子。"
                    ),
                    suggestion="打开这一章重新保存一次正文，或通过历史版本/导入恢复正文。",
                    chapter_id=chapter.id,
                    chapter_no=chapter.chapter_no,
                )
            )

    fact_rows = list(
        session.exec(
            select(FactEvent).where(
                FactEvent.project_id == project_id,
                FactEvent.chapter_id.is_not(None),
            )
        ).all()
    )
    orphan_facts = [
        fact
        for fact in fact_rows
        if fact.chapter_id
        and fact.chapter_id not in chapter_ids
        and fact.status in {"confirmed", "proposed"}
    ]
    if orphan_facts:
        confirmed = sum(1 for fact in orphan_facts if fact.status == "confirmed")
        proposed = sum(1 for fact in orphan_facts if fact.status == "proposed")
        digest = hashlib.sha1(
            ",".join(sorted(fact.id for fact in orphan_facts)).encode("utf-8")
        ).hexdigest()[:10]
        issues.append(
            _make_issue(
                key=f"fact:orphan_chapters:{digest}",
                category="fact",
                check_key="fact_chapters",
                type="orphan_fact_chapter",
                type_label="事实章节失效",
                severity="warning",
                title=f"事实账本有 {len(orphan_facts)} 条记录指向已不存在的章节",
                message=(
                    f"其中已确认 {confirmed} 条、待确认 {proposed} 条。章节被删除或合并后，"
                    "这些事实仍绑定在旧章节上，时间线和上下文注入可能对不上章节。"
                ),
                suggestion="打开全书事实账本，检查并删除这些旧记录，或回到现有章节重新提取事实。",
                fact_id=orphan_facts[0].id,
            )
        )
    return issues


def _dismissal_map(session: Session, project_id: str) -> dict[str, ConsistencyDismissal]:
    rows = session.exec(
        select(ConsistencyDismissal).where(ConsistencyDismissal.project_id == project_id)
    ).all()
    return {row.issue_key: row for row in rows}


def build_consistency_tracker(session: Session, project_id: str) -> dict[str, Any]:
    chapters = list(
        session.exec(
            select(Chapter)
            .where(Chapter.project_id == project_id)
            .order_by(Chapter.chapter_no.asc())
        ).all()
    )
    chapter_by_id = {chapter.id: chapter for chapter in chapters}
    chapter_by_no = {int(chapter.chapter_no): chapter for chapter in chapters if chapter.chapter_no}

    issues: list[dict[str, Any]] = []
    issues.extend(
        _collect_character_issues(session, project_id, chapters, chapter_by_id, chapter_by_no)
    )
    issues.extend(_collect_foreshadow_issues(session, project_id, chapter_by_no))
    issues.extend(_collect_setting_issues(session, project_id))
    issues.extend(_collect_structure_and_fact_issues(session, project_id, chapters))

    dismissals = _dismissal_map(session, project_id)
    for issue in issues:
        dismissal = dismissals.get(issue["key"])
        if dismissal is not None:
            issue["dismissed"] = True
            issue["dismissal_note"] = dismissal.note
            issue["dismissed_at"] = dismissal.created_at.isoformat() if dismissal.created_at else None

    issues.sort(
        key=lambda item: (
            1 if item["dismissed"] else 0,
            SEVERITY_ORDER.get(item["severity"], 9),
            -(item.get("chapter_no") or 0),
            item.get("title") or "",
        )
    )

    active_issues = [item for item in issues if not item["dismissed"]]
    dismissed_issues = [item for item in issues if item["dismissed"]]
    active_warnings = [item for item in active_issues if item["severity"] == "warning"]
    active_infos = [item for item in active_issues if item["severity"] == "info"]
    active_check_keys = {item["check_key"] for item in active_issues}

    category_stats = []
    for category in CATEGORY_ORDER:
        items = [item for item in issues if item["category"] == category]
        active = [item for item in items if not item["dismissed"]]
        category_stats.append(
            {
                "key": category,
                "label": CATEGORY_LABELS_CONSISTENCY[category],
                "warning_count": sum(1 for item in active if item["severity"] == "warning"),
                "info_count": sum(1 for item in active if item["severity"] == "info"),
                "active_count": len(active),
                "dismissed_count": sum(1 for item in items if item["dismissed"]),
                "total_count": len(items),
            }
        )

    checks = [
        {
            "key": rule["key"],
            "label": rule["label"],
            "category": rule["category"],
            "category_label": CATEGORY_LABELS_CONSISTENCY[rule["category"]],
            "status": "issue" if rule["key"] in active_check_keys else "ok",
        }
        for rule in CHECK_RULES
    ]

    return {
        "checked_at": _now().isoformat(),
        "stats": {
            "warning_count": len(active_warnings),
            "info_count": len(active_infos),
            "active_count": len(active_issues),
            "dismissed_count": len(dismissed_issues),
            "dismissed_warning_count": sum(
                1 for item in dismissed_issues if item["severity"] == "warning"
            ),
            "dismissed_info_count": sum(
                1 for item in dismissed_issues if item["severity"] == "info"
            ),
            "total_count": len(issues),
            "checks_run": len(CHECK_RULES),
            "checks_with_issues": len(active_check_keys),
            "checks_passed": len(CHECK_RULES) - len(active_check_keys),
        },
        "categories": category_stats,
        "checks": checks,
        "issues": issues,
    }


def dismiss_issue(
    session: Session,
    project_id: str,
    issue_key: str,
    note: str | None = None,
) -> ConsistencyDismissal:
    clean_key = (issue_key or "").strip()[:300]
    if not clean_key:
        raise ValueError("提醒标识不能为空")
    clean_note = re.sub(r"\s+", " ", (note or "").strip())[:500] or None
    existing = session.exec(
        select(ConsistencyDismissal).where(
            ConsistencyDismissal.project_id == project_id,
            ConsistencyDismissal.issue_key == clean_key,
        )
    ).first()
    if existing is None:
        existing = ConsistencyDismissal(
            project_id=project_id,
            issue_key=clean_key,
            note=clean_note,
            created_at=_now(),
        )
    else:
        existing.note = clean_note
        existing.created_at = _now()
    session.add(existing)
    session.commit()
    session.refresh(existing)
    return existing


def restore_issue(session: Session, project_id: str, issue_key: str) -> bool:
    clean_key = (issue_key or "").strip()[:300]
    if not clean_key:
        raise ValueError("提醒标识不能为空")
    existing = session.exec(
        select(ConsistencyDismissal).where(
            ConsistencyDismissal.project_id == project_id,
            ConsistencyDismissal.issue_key == clean_key,
        )
    ).first()
    if existing is None:
        return False
    session.delete(existing)
    session.commit()
    return True