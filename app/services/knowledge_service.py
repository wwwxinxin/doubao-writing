from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from app.models import Chapter, FactEvent, Project

KNOWLEDGE_EVENT_TYPE = "knowledge"
KNOWLEDGE_STATE_LABELS = {
    "knows": "知道",
    "does_not_know": "不知道",
    "suspects": "怀疑",
    "mistaken": "误以为",
}
_STATE_ALIASES = {
    "knows": "knows",
    "know": "knows",
    "known": "knows",
    "aware": "knows",
    "知道": "knows",
    "明确知道": "knows",
    "知情": "knows",
    "does_not_know": "does_not_know",
    "doesnt_know": "does_not_know",
    "doesn't_know": "does_not_know",
    "unknown": "does_not_know",
    "unaware": "does_not_know",
    "不知道": "does_not_know",
    "不知": "does_not_know",
    "不知情": "does_not_know",
    "未告知": "does_not_know",
    "suspects": "suspects",
    "suspect": "suspects",
    "suspected": "suspects",
    "怀疑": "suspects",
    "猜测": "suspects",
    "mistaken": "mistaken",
    "misunderstood": "mistaken",
    "误以为": "mistaken",
    "误解": "mistaken",
}
_KNOW_VERB_RE = re.compile(
    r"(知道|得知|知晓|明白|发现|意识到|想起|记得|听说|掌握|确认|看过|读过|清楚)"
)
_NEGATED_KNOW_RE = re.compile(
    r"(不知道|并不知|不知情|未听说|没听说|没有听说|不曾知道|不明白|并未发现|没发现|"
    r"没有发现|没意识到|没有意识到|不记得|记不起|不清楚|并不清楚|没看过|没读过|未掌握)"
)
_CERTAIN_RE = re.compile(r"(确信|确定|肯定|证实|早就知道|亲手确认|已经知道|知道)")


def normalize_knowledge_state(value: Any) -> str:
    text = str(value or "").strip().lower()
    return _STATE_ALIASES.get(text, "knows")


def knowledge_state_label(value: Any) -> str:
    return KNOWLEDGE_STATE_LABELS.get(normalize_knowledge_state(value), "知道")


def _compact_text(text: str, limit: int = 180) -> str:
    value = re.sub(r"\s+", " ", text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _chapter_map(session: Session, project_id: str) -> dict[str, tuple[int, str | None]]:
    chapters = session.exec(
        select(Chapter).where(Chapter.project_id == project_id)
    ).all()
    return {chapter.id: (int(chapter.chapter_no or 0), chapter.title) for chapter in chapters}


def _parse_knowledge_fact(
    fact: FactEvent,
    chapter_map: dict[str, tuple[int, str | None]],
) -> dict[str, Any] | None:
    if fact.event_type != KNOWLEDGE_EVENT_TYPE:
        return None
    try:
        payload = json.loads(fact.payload_json or "{}")
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    knower = str(fact.entity_name or payload.get("knower") or "").strip()
    if not knower:
        return None
    state = normalize_knowledge_state(
        payload.get("knowledge_state") or payload.get("state")
    )
    title = str(
        payload.get("knowledge_title")
        or payload.get("title")
        or payload.get("knowledge_content")
        or fact.content
        or ""
    ).strip()
    key = str(payload.get("knowledge_key") or title).strip()[:120]
    chapter_no, chapter_title = chapter_map.get(fact.chapter_id or "", (None, None))
    return {
        "fact_id": fact.id,
        "knower": knower,
        "key": key or title,
        "title": title or fact.content[:80],
        "state": state,
        "state_label": knowledge_state_label(state),
        "content": fact.content,
        "status": fact.status,
        "chapter_id": fact.chapter_id,
        "chapter_no": chapter_no,
        "chapter_title": chapter_title,
        "created_at": fact.created_at,
        "confirmed_at": fact.confirmed_at,
        "payload": payload,
    }


def _collect_entries(
    session: Session,
    project_id: str,
    *,
    statuses: tuple[str, ...] = ("confirmed",),
) -> list[dict[str, Any]]:
    chapter_map = _chapter_map(session, project_id)
    facts = session.exec(
        select(FactEvent)
        .where(
            FactEvent.project_id == project_id,
            FactEvent.event_type == KNOWLEDGE_EVENT_TYPE,
            FactEvent.status.in_(list(statuses)),
        )
        .order_by(FactEvent.created_at.asc())
    ).all()
    entries: list[dict[str, Any]] = []
    for fact in facts:
        parsed = _parse_knowledge_fact(fact, chapter_map)
        if parsed is not None:
            entries.append(parsed)
    return entries


def latest_confirmed_boundaries(
    session: Session,
    project_id: str,
    *,
    before_chapter_no: int | None = None,
    exclude_chapter_id: str | None = None,
) -> list[dict[str, Any]]:
    """返回当前生效的已确认角色认知边界（按 knower + key 取最新一条）。"""
    entries = _collect_entries(session, project_id, statuses=("confirmed",))
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in entries:
        chapter_no = entry.get("chapter_no")
        if exclude_chapter_id and entry.get("chapter_id") == exclude_chapter_id:
            continue
        if before_chapter_no is not None and chapter_no is not None and int(chapter_no) >= int(before_chapter_no):
            continue
        key = (str(entry["knower"]).casefold(), str(entry["key"]).casefold())
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = entry
            continue
        old_no = existing.get("chapter_no")
        new_no = entry.get("chapter_no")
        old_rank = (int(old_no) if old_no is not None else -1, str(existing.get("created_at") or ""))
        new_rank = (int(new_no) if new_no is not None else -1, str(entry.get("created_at") or ""))
        if new_rank >= old_rank:
            grouped[key] = entry
    result = list(grouped.values())
    result.sort(key=lambda item: (str(item["knower"]), str(item["key"])))
    return result


def build_knowledge_context(
    session: Session,
    project_id: str,
    chapter: Chapter,
    *,
    max_chars: int = 700,
) -> tuple[str, dict[str, Any]]:
    """生成可注入正文/审稿/修复上下文的高优先级角色认知边界卡。"""
    limit = max(200, int(max_chars or 700))
    entries = latest_confirmed_boundaries(
        session,
        project_id,
        before_chapter_no=int(chapter.chapter_no or 1),
        exclude_chapter_id=chapter.id,
    )
    if not entries:
        return "", {"included": False, "characters": 0, "entries": 0, "chars": 0}

    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        grouped.setdefault(str(entry["knower"]), []).append(entry)
    ordered_states = ("knows", "suspects", "does_not_know", "mistaken")
    lines: list[str] = []
    for knower in sorted(grouped):
        items = sorted(
            grouped[knower],
            key=lambda item: (ordered_states.index(item["state"]), str(item["title"])),
        )
        fragments = [
            f"{item['state_label']}「{_compact_text(str(item['title']), 46)}」"
            for item in items[:12]
        ]
        if len(items) > 12:
            fragments.append(f"另有 {len(items) - 12} 条")
        lines.append(f"- {knower}：" + "；".join(fragments))

    header = (
        "【角色认知边界】\n"
        "以下为已确认的角色认知状态：只能把“知道”的信息作为该角色的判断、对白或行动依据；"
        "“不知道”的信息不得被该角色提前知晓或当作推理前提；“怀疑”只能写成猜测，不能写成已证实事实；"
        "“误以为”不得被叙述当作客观真相。角色若在本章新获知信息，必须在正文中写清获得来源。"
    )
    body = "\n".join(lines)
    section = f"{header}\n{body}"
    if len(section) > limit:
        section = section[: limit - 1].rstrip() + "…"
    return section, {
        "included": True,
        "characters": len(grouped),
        "entries": len(entries),
        "chars": len(section),
    }


def build_knowledge_panel(session: Session, project_id: str) -> dict[str, Any]:
    """角色认知边界面板：已确认边界按角色分组，待确认/已忽略条目单独列出。"""
    all_entries = _collect_entries(
        session,
        project_id,
        statuses=("confirmed", "proposed", "rejected", "archived"),
    )
    confirmed = latest_confirmed_boundaries(session, project_id)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in confirmed:
        grouped.setdefault(str(entry["knower"]), []).append(entry)
    characters = []
    for knower in sorted(grouped):
        items = grouped[knower]
        characters.append(
            {
                "name": knower,
                "entries": items,
                "counts": {
                    state: sum(1 for item in items if item["state"] == state)
                    for state in KNOWLEDGE_STATE_LABELS
                },
            }
        )
    proposed = [item for item in all_entries if item["status"] == "proposed"]
    return {
        "stats": {
            "character_count": len(characters),
            "confirmed_count": len(confirmed),
            "proposed_count": len(proposed),
            "total_events": len(all_entries),
        },
        "characters": characters,
        "proposed": proposed,
        "entries": all_entries,
        "state_labels": KNOWLEDGE_STATE_LABELS,
    }


def create_manual_knowledge(
    session: Session,
    *,
    project_id: str,
    knower: str,
    state: str,
    title: str,
    knowledge_key: str | None = None,
    content: str | None = None,
    chapter_id: str | None = None,
) -> FactEvent:
    clean_knower = str(knower or "").strip()
    clean_title = str(title or "").strip()
    if not clean_knower:
        raise ValueError("请填写角色名（谁知道）")
    if not clean_title:
        raise ValueError("请填写被认知的信息")
    normalized_state = normalize_knowledge_state(state)
    state_label = knowledge_state_label(normalized_state)
    clean_key = str(knowledge_key or clean_title).strip()[:120]
    clean_content = str(content or "").strip() or f"{clean_knower}{state_label}：{clean_title}"
    payload = {
        "knowledge_key": clean_key,
        "knowledge_title": clean_title[:200],
        "knowledge_state": normalized_state,
    }
    fact = FactEvent(
        project_id=project_id,
        chapter_id=chapter_id,
        chapter_version_id=None,
        event_type=KNOWLEDGE_EVENT_TYPE,
        entity_type="character",
        entity_name=clean_knower[:100],
        content=clean_content[:2000],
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


def _normalize_match_text(text: str) -> str:
    return re.sub(r"[\s，。、！？；：,.!?;:\"'“”‘’（）()《》〈〉【】\[\]—\-…]+", "", text or "").lower()


def _shared_bigrams(left: str, right: str) -> int:
    a = _normalize_match_text(left)
    b = _normalize_match_text(right)
    if len(a) < 2 or len(b) < 2:
        return 1 if a and a == b else 0
    bigrams_a = {a[i : i + 2] for i in range(len(a) - 1)}
    bigrams_b = {b[i : i + 2] for i in range(len(b) - 1)}
    return len(bigrams_a & bigrams_b)


def _sentence_spans(text: str) -> list[str]:
    spans: list[str] = []
    for line in (text or "").splitlines():
        for part in re.split(r"(?<=[。！？!?；;])", line):
            cleaned = part.strip()
            if cleaned:
                spans.append(cleaned)
    return spans


def run_knowledge_prechecks(
    session: Session,
    project: Project,
    chapter: Chapter,
    draft_text: str,
    blueprint: dict[str, Any] | None = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """确定性检查明显违反角色认知边界的表述（只查已确认边界，保守命中）。"""
    entries = latest_confirmed_boundaries(
        session,
        project.id,
        before_chapter_no=int(chapter.chapter_no or 1),
        exclude_chapter_id=chapter.id,
    )
    issues: list[dict[str, str]] = []
    sentences = _sentence_spans(draft_text or "")
    checked = 0
    for entry in entries:
        state = entry.get("state")
        if state not in {"does_not_know", "suspects"}:
            continue
        knower = str(entry.get("knower") or "")
        title = str(entry.get("title") or "")
        if not knower or not title:
            continue
        checked += 1
        for sentence in sentences:
            if knower not in sentence:
                continue
            if _shared_bigrams(sentence, title) < 2:
                continue
            if state == "does_not_know":
                if _NEGATED_KNOW_RE.search(sentence):
                    continue
                match = _KNOW_VERB_RE.search(sentence)
                if not match:
                    continue
                code = "knowledge_boundary_violation"
                desc = (
                    f"角色认知边界冲突：已确认「{knower}不知道「{_compact_text(title, 40)}」」，"
                    f"但正文出现其已知晓的表述「{match.group(1)}」。"
                )
                suggestion = (
                    "改写为不知道/听闻未证实的状态；若本章确实要让该角色获知，必须在本章正文写出"
                    "可信的获知来源，并确认后再更新角色认知边界。"
                )
            else:
                if _NEGATED_KNOW_RE.search(sentence):
                    continue
                match = _CERTAIN_RE.search(sentence)
                if not match:
                    continue
                code = "knowledge_boundary_violation"
                desc = (
                    f"角色认知边界冲突：已确认「{knower}只是怀疑「{_compact_text(title, 40)}」」，"
                    f"但正文写成已确定（「{match.group(1)}」）。"
                )
                suggestion = "把该句改为猜测、传闻或未证实判断；除非正文写出确凿证据和获知过程。"
            issues.append(
                {
                    "severity": "major",
                    "category": "character",
                    "description": desc,
                    "evidence": _compact_text(sentence, 220),
                    "suggestion": suggestion,
                    "source": "precheck",
                    "code": code,
                }
            )
            break
    return issues, {"boundaries_checked": checked, "violations": len(issues)}