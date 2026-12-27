from __future__ import annotations

import json
import re
from typing import Any

from sqlmodel import Session, select

from app.models import Chapter, Outline, Project
from app.services import review_service

TEMPORAL_PATTERN = re.compile(
    r"(?:"
    r"\d{2,4}\s*年|"
    r"(?:\d{1,2}|[一二三四五六七八九十]{1,3})月(?:\d{1,2}|[一二三四五六七八九十]{1,3})[日号]?|"
    r"农历[一二三四五六七八九十廿卅\d]{1,3}月?|"
    r"[0-9零一二两三四五六七八九十百]{1,4}年前|"
    r"[0-9零一二两三四五六七八九十百]{1,4}岁|"
    r"十一点四十七分|差一刻|零点|子时|丑时|寅时|卯时|辰时|巳时|午时|未时|申时|酉时|戌时|亥时|"
    r"凌晨|清晨|早上|上午|中午|下午|傍晚|夜里|半夜|午夜|今夜|今晚|明晚|昨晚|昨夜|次日|第二天|"
    r"[0-9一二两三四五六七八九十]{1,3}点(?:[0-9一二两三四五六七八九十]{1,3}分?)?|"
    r"[0-9一二两三四五六七八九十]{1,3}分钟(?:后|之后|前)?|"
    r"潮汐|潮位|潮水|涨潮|退潮|满潮|低潮|大潮"
    r")"
)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;\n])")
YEAR_CLAIM_RE = re.compile(r"(?P<years>[0-9零一二两三四五六七八九十百]{1,4})年前")
TIDE_KEYWORDS = ("最低潮", "潮水最低", "潮汐最低", "低潮", "退潮", "高潮", "满潮")
CLOCK_RE = re.compile(
    r"(?P<hour>[0-9零一二两三四五六七八九十]{1,3})点(?:(?P<minute>[0-9零一二两三四五六七八九十]{1,3})分?)?"
)
REL_MINUTE_RE = re.compile(
    r"(?P<minute>[0-9零一二两三四五六七八九十]{1,3})分钟(?:后|之后|前)?"
)
EVENT_KEYWORDS = (
    "失踪",
    "去世",
    "遇难",
    "失联",
    "沉没",
    "出海",
    "离开",
    "消失",
    "死亡",
    "搬走",
    "被带走",
    "消失",
)


def _compact(text: str, limit: int = 160) -> str:
    value = re.sub(r"\s+", " ", text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _issue(
    code: str,
    severity: str,
    category: str,
    description: str,
    *,
    evidence: str = "",
    suggestion: str = "",
) -> dict[str, str]:
    return {
        "severity": severity,
        "category": category,
        "description": description,
        "evidence": evidence[:300],
        "suggestion": suggestion,
        "source": "precheck",
        "code": code,
    }


def _cn_number_to_int(value: str) -> int | None:
    text = (value or "").strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    digits = {
        "零": 0,
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }
    if text == "十":
        return 10
    total = 0
    current = 0
    for char in text:
        if char in digits:
            current = digits[char]
        elif char == "十":
            total += (current or 1) * 10
            current = 0
        elif char == "百":
            total += (current or 1) * 100
            current = 0
        else:
            return None
    return total + current


def _split_sentences(text: str) -> list[str]:
    chunks = [part.strip() for part in SENTENCE_SPLIT_RE.split(text or "") if part.strip()]
    return [re.sub(r"\s+", " ", chunk) for chunk in chunks if chunk]


def _temporal_sentences(text: str, *, limit: int = 3, max_chars: int = 140) -> list[str]:
    selected: list[str] = []
    seen: set[str] = set()
    for sentence in _split_sentences(text):
        if not TEMPORAL_PATTERN.search(sentence):
            continue
        cleaned = sentence.strip()
        if not cleaned:
            continue
        if len(cleaned) > max_chars:
            cleaned = cleaned[: max_chars - 1].rstrip() + "…"
        key = re.sub(r"\s+", "", cleaned)
        if key in seen:
            continue
        seen.add(key)
        selected.append(cleaned)
        if len(selected) >= limit:
            break
    return selected


def _flatten_json_strings(value: Any, *, limit: int = 80) -> list[str]:
    items: list[str] = []
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned:
            items.append(cleaned)
    elif isinstance(value, list):
        for item in value:
            items.extend(_flatten_json_strings(item, limit=limit))
            if len(items) >= limit:
                break
    elif isinstance(value, dict):
        for key in ("summary", "goal", "conflict", "must_happen", "content", "chapter_end_hook", "pov", "expected_state_changes"):
            if key in value:
                items.extend(_flatten_json_strings(value[key], limit=limit))
                if len(items) >= limit:
                    break
        if len(items) < limit:
            for key, item in value.items():
                if key in {"summary", "goal", "conflict", "must_happen", "content", "chapter_end_hook", "pov", "expected_state_changes"}:
                    continue
                if isinstance(item, (str, list, dict)):
                    items.extend(_flatten_json_strings(item, limit=limit - len(items)))
                if len(items) >= limit:
                    break
    return items[:limit]


def _latest_outline_text(session: Session, project_id: str, level: str) -> str:
    approved = session.exec(
        select(Outline)
        .where(
            Outline.project_id == project_id,
            Outline.level == level,
            Outline.status == "approved",
        )
        .order_by(Outline.version_no.desc())
    ).first()
    outline = approved
    if outline is None:
        outline = session.exec(
            select(Outline)
            .where(Outline.project_id == project_id, Outline.level == level)
            .order_by(Outline.version_no.desc())
        ).first()
    return (outline.content_md or "") if outline else ""


def _previous_chapters(session: Session, project_id: str, chapter: Chapter) -> list[Chapter]:
    return list(
        session.exec(
            select(Chapter)
            .where(
                Chapter.project_id == project_id,
                Chapter.chapter_no < chapter.chapter_no,
            )
            .order_by(Chapter.chapter_no.desc())
            .limit(2)
        ).all()
    )


def _blueprint_dict(blueprint: dict[str, Any] | None) -> dict[str, Any]:
    return blueprint if isinstance(blueprint, dict) else {}


def collect_timeline_sources(
    session: Session,
    project: Project,
    chapter: Chapter,
    blueprint: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """收集总纲/卷纲/本章蓝图/前两章正文中的时间与数字锚点句子。"""
    blueprint_dict = _blueprint_dict(blueprint)
    sources: list[dict[str, Any]] = []
    l1_text = _latest_outline_text(session, project.id, "L1")
    if l1_text:
        sources.append(
            {
                "label": "L1 总纲",
                "kind": "outline",
                "chapter_no": 0,
                "sentences": _temporal_sentences(l1_text, limit=2),
                "sentences_all": _split_sentences(l1_text),
            }
        )
    l2_text = _latest_outline_text(session, project.id, "L2")
    if l2_text:
        sources.append(
            {
                "label": "L2 卷纲",
                "kind": "outline",
                "chapter_no": 0,
                "sentences": _temporal_sentences(l2_text, limit=1),
                "sentences_all": _split_sentences(l2_text),
            }
        )
    blueprint_text = "；".join(_flatten_json_strings(blueprint_dict))
    if blueprint_text:
        blueprint_sources = [
            {"label": "本章摘要", "text": chapter.summary or ""},
            {"label": "本章蓝图", "text": blueprint_text},
        ]
        # 合并为一张锚点卡，避免章节摘要与蓝图分散成太多行。
        sentences: list[str] = []
        seen: set[str] = set()
        for item in blueprint_sources:
            for sentence in _temporal_sentences(item["text"], limit=3):
                key = re.sub(r"\s+", "", sentence)
                if key in seen:
                    continue
                seen.add(key)
                sentences.append(sentence)
                if len(sentences) >= 4:
                    break
            if len(sentences) >= 4:
                break
        sources.append(
            {
                "label": "本章蓝图/摘要",
                "kind": "blueprint",
                "chapter_no": chapter.chapter_no,
                "sentences": sentences[:4],
                "sentences_all": _split_sentences(blueprint_text),
            }
        )
    for prev in _previous_chapters(session, project.id, chapter):
        version = review_service.get_current_content_version(session, prev)
        content = (version.content_md or "").strip() if version else ""
        recap = (prev.recap or "").strip()
        sentences: list[str] = []
        seen: set[str] = set()
        for text in (recap, content):
            for sentence in _temporal_sentences(text, limit=3):
                key = re.sub(r"\s+", "", sentence)
                if key in seen:
                    continue
                seen.add(key)
                sentences.append(sentence)
                if len(sentences) >= 3:
                    break
            if len(sentences) >= 3:
                break
        prev_blueprint = ""
        try:
            prev_blueprint = json.dumps(
                json.loads(prev.blueprint_json or "{}"), ensure_ascii=False
            )
        except Exception:  # noqa: BLE001
            prev_blueprint = ""
        sources.append(
            {
                "label": f"第 {prev.chapter_no} 章《{prev.title or '未命名'}》",
                "kind": "previous",
                "chapter_no": prev.chapter_no,
                "sentences": sentences,
                "sentences_all": _split_sentences(content),
                "blueprint_text": prev_blueprint,
                "content": content,
            }
        )
    return sources


def build_timeline_anchor_context(
    session: Session,
    project: Project,
    chapter: Chapter,
    blueprint: dict[str, Any] | None = None,
    *,
    max_chars: int = 900,
) -> tuple[str, dict[str, Any]]:
    """组装注入正文/审稿/修复上下文的时间线与数字锚点卡。"""
    max_chars = max(300, int(max_chars))
    sources = collect_timeline_sources(session, project, chapter, blueprint)
    lines: list[str] = []
    for source in sources:
        sentences = source.get("sentences") or []
        if not sentences:
            continue
        body = " ".join(sentences[:3])
        if len(body) > 260:
            body = body[:259].rstrip() + "…"
        lines.append(f"- {source['label']}：{body}")
    if not lines:
        return "", {"included": False, "anchors": 0, "chars": 0}
    header = (
        "【时间线与数字锚点】以下日期、年份、年龄、失踪/相识年数、潮汐与时刻必须与前文一致；"
        "不得自行换算农历/公历/星期，锚点没有给出换算时只用相对时间或模糊表述；"
        "不得把上一章已经发生的事件在章首重新演一遍。"
    )
    text = header + "\n" + "\n".join(lines)
    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text, {"included": True, "anchors": len(lines), "chars": len(text)}


def _known_character_names(
    session: Session,
    project_id: str,
    current_blueprint: dict[str, Any] | None = None,
    extra_texts: list[str] | None = None,
) -> list[str]:
    names: set[str] = set()

    def add_from_blueprint(blueprint: Any) -> None:
        if not isinstance(blueprint, dict):
            return
        arcs = blueprint.get("character_arcs")
        if isinstance(arcs, list):
            for item in arcs:
                if isinstance(item, dict):
                    name = str(item.get("name") or "").strip()
                    if 2 <= len(name) <= 4:
                        names.add(name)
        serialized = json.dumps(blueprint, ensure_ascii=False)
        # 中文小说角色常用“阿X”称呼；只作为候选名，仅当同一时间声明窗口出现时才使用。
        for match in re.findall(r"阿[\u4e00-\u9fff]", serialized):
            names.add(match)

    add_from_blueprint(current_blueprint)
    chapters = session.exec(select(Chapter).where(Chapter.project_id == project_id)).all()
    for item in chapters:
        try:
            add_from_blueprint(json.loads(item.blueprint_json or "{}"))
        except Exception:  # noqa: BLE001
            continue
    for text in extra_texts or []:
        for match in re.findall(r"阿[\u4e00-\u9fff]", text or ""):
            names.add(match)
    return sorted(names, key=lambda item: (-len(item), item))


def _nearest_known_name(text: str, position: int, names: list[str]) -> str | None:
    window_before = text[max(0, position - 40) : position]
    best_name: str | None = None
    best_distance = 999
    for name in names:
        pos = window_before.rfind(name)
        if pos >= 0:
            distance = len(window_before) - (pos + len(name))
            if distance < best_distance:
                best_distance = distance
                best_name = name
    if best_name:
        return best_name
    window_after = text[position : position + 16]
    for name in names:
        pos = window_after.find(name)
        if pos >= 0:
            return name
    return None


def _extract_year_claims(text: str, names: list[str]) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    for match in YEAR_CLAIM_RE.finditer(text or ""):
        years = _cn_number_to_int(match.group("years"))
        if years is None or years <= 0 or years > 200:
            continue
        name = _nearest_known_name(text, match.start(), names)
        if not name:
            continue
        tail = text[match.end() : match.end() + 18]
        event = next((keyword for keyword in EVENT_KEYWORDS if keyword in tail), None)
        if not event:
            before = text[max(0, match.start() - 18) : match.start()]
            event = next((keyword for keyword in EVENT_KEYWORDS if keyword in before), None)
        if not event:
            continue
        claims.append(
            {
                "name": name,
                "event": event,
                "years": years,
                "sentence": _compact(text[max(0, match.start() - 28) : match.end() + 24], 120),
            }
        )
    return claims


def _extract_tide_times(text: str) -> dict[str, Any]:
    absolute: dict[int, str] = {}
    relative: dict[int, str] = {}
    clause_split = re.compile(r"[，,；;。！？!?]")
    for sentence in _split_sentences(text):
        if not any(keyword in sentence for keyword in TIDE_KEYWORDS):
            continue
        low_tide_keywords = ("最低潮", "潮水最低", "潮汐最低", "低潮", "退潮")
        clauses = [part.strip() for part in clause_split.split(sentence) if part.strip()]
        # 钟点可以出现在低潮分句本身，或紧邻的“钟点，潮汐最低”分句里；
        # 但带“现在/此刻/当时”的当前时间分句要被排除，避免把场景当前时刻误判为潮汐时刻。
        current_time_markers = ("现在", "此刻", "目前", "当时", "刚过", "已是", "快到")
        for clause_index, clause in enumerate(clauses):
            if not any(keyword in clause for keyword in low_tide_keywords):
                continue
            candidate_clauses = [clause]
            if clause_index > 0:
                previous = clauses[clause_index - 1]
                if not any(marker in previous for marker in current_time_markers):
                    candidate_clauses.append(previous)
            if clause_index + 1 < len(clauses):
                following = clauses[clause_index + 1]
                if not any(marker in following for marker in current_time_markers):
                    candidate_clauses.append(following)
            for candidate in candidate_clauses:
                for match in CLOCK_RE.finditer(candidate):
                    hour = _cn_number_to_int(match.group("hour"))
                    minute = _cn_number_to_int(match.group("minute") or "0")
                    if hour is None or minute is None or hour > 24 or minute > 59:
                        continue
                    total_minutes = (hour % 24) * 60 + minute
                    absolute.setdefault(total_minutes, _compact(clause, 100))
        # 倒计时只需与低潮关键词距离较近，避免抓取场景里无关的“十五分钟后”。
        for keyword in low_tide_keywords:
            for keyword_match in re.finditer(re.escape(keyword), sentence):
                window_start = max(0, keyword_match.start() - 20)
                window_end = min(len(sentence), keyword_match.end() + 22)
                window = sentence[window_start:window_end]
                for match in REL_MINUTE_RE.finditer(window):
                    minute = _cn_number_to_int(match.group("minute"))
                    if minute is None or minute > 600:
                        continue
                    context = window[max(0, match.start() - 8) : match.end() + 8]
                    if any(token in context for token in ("后", "之后", "前", "还有", "只有", "还剩")):
                        relative.setdefault(minute, _compact(window, 100))
    return {
        "absolute": [f"{minutes // 60:02d}:{minutes % 60:02d}｜{text}" for minutes, text in sorted(absolute.items())],
        "absolute_keys": list(sorted(absolute.keys())),
        "relative": [f"{minutes} 分钟｜{text}" for minutes, text in sorted(relative.items())],
        "relative_keys": list(sorted(relative.keys())),
    }


def _longest_opening_overlap(previous_text: str, opening: str, *, window: int = 10) -> tuple[int, str]:
    def normalize(value: str) -> str:
        return re.sub(r"[\s，。！？；：、,.!?;:\"'“”‘’（）()《》〈〉【】\[\]—\-…]+", "", value or "")

    prev = normalize(previous_text)[-800:]
    curr = normalize(opening)[:400]
    if len(prev) < window or len(curr) < window:
        return 0, ""
    best_len = 0
    best_text = ""
    index = 0
    while index <= len(curr) - window:
        probe = curr[index : index + window]
        pos = prev.find(probe)
        if pos < 0:
            index += 1
            continue
        length = window
        while (
            index + length < len(curr)
            and pos + length < len(prev)
            and curr[index + length] == prev[pos + length]
        ):
            length += 1
        if length > best_len:
            best_len = length
            best_text = curr[index : index + length]
        index += 1
    return best_len, best_text


def run_timeline_prechecks(
    session: Session,
    project: Project,
    chapter: Chapter,
    draft_text: str,
    blueprint: dict[str, Any] | None = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """确定性的时间线/数字预检：年数冲突、潮汐时刻冲突、章首重复上一章结尾。"""
    draft = draft_text or ""
    blueprint_dict = _blueprint_dict(blueprint)
    issues: list[dict[str, str]] = []
    sources = collect_timeline_sources(session, project, chapter, blueprint_dict)
    extra_texts = [str(source.get("content") or "") for source in sources]
    names = _known_character_names(session, project.id, blueprint_dict, extra_texts)
    reference_claims: dict[tuple[str, str], list[dict[str, Any]]] = {}
    if names:
        for source in sources:
            if source.get("kind") == "previous":
                ref_text = source.get("content") or ""
            else:
                ref_text = " ".join(source.get("sentences_all") or [])
            if source.get("kind") == "previous" and source.get("blueprint_text"):
                ref_text = (source.get("blueprint_text") or "") + "\n" + ref_text
            for claim in _extract_year_claims(ref_text, names):
                reference_claims.setdefault((claim["name"], claim["event"]), []).append(claim)

    draft_claims = _extract_year_claims(draft, names)
    conflicts: list[str] = []
    seen_claims: set[tuple[str, str, int]] = set()
    for claim in draft_claims:
        key = (claim["name"], claim["event"])
        if (claim["name"], claim["event"], claim["years"]) in seen_claims:
            continue
        seen_claims.add((claim["name"], claim["event"], claim["years"]))
        for ref in reference_claims.get(key, []):
            if abs(ref["years"] - claim["years"]) >= 1:
                conflicts.append(
                    f"{claim['name']}「{claim['event']}」正文为 {claim['years']} 年前，"
                    f"前文/蓝图为 {ref['years']} 年前（正文：{claim['sentence']}；参考：{ref['sentence']}）"
                )
                break
    # 同一章内同一人物同一事件出现不同年数，也属于确定性矛盾。
    if not conflicts:
        grouped: dict[tuple[str, str], set[int]] = {}
        for claim in draft_claims:
            grouped.setdefault((claim["name"], claim["event"]), set()).add(claim["years"])
        for (name, event), years_set in grouped.items():
            if len(years_set) > 1:
                conflicts.append(f"{name}「{event}」在本章同时出现 {'、'.join(str(v) for v in sorted(years_set))} 年前")
    if conflicts:
        issues.append(
            _issue(
                "timeline_year_conflict",
                "major",
                "continuity",
                "时间线年数与前文/蓝图或本章内部冲突：" + "；".join(conflicts[:2]),
                evidence=conflicts[0],
                suggestion="统一人物失踪/死亡/离开的年数，或删去无法与前文对齐的精确年数，改写为模糊时间并保持前后一致。",
            )
        )

    tide = _extract_tide_times(draft)
    if len(tide["absolute_keys"]) >= 2:
        issues.append(
            _issue(
                "tide_time_conflict",
                "major",
                "continuity",
                "同一章内对最低潮/退潮给出了多个不同的钟点时刻，彼此矛盾。",
                evidence="；".join(tide["absolute"][:2]),
                suggestion="统一本章潮汐时刻，或明确区分“当前潮”与“下一次潮”并写清日期/时段，避免两个钟点都被写成最低潮。",
            )
        )
    elif len(tide["relative_keys"]) >= 2:
        distinct = tide["relative_keys"]
        if max(distinct) - min(distinct) >= 10:
            issues.append(
                _issue(
                    "tide_time_conflict",
                    "minor",
                    "continuity",
                    "同一章内对最低潮出现了两个不同的倒计时，容易让读者误判时间。",
                    evidence="；".join(tide["relative"][:2]),
                    suggestion="核对当前时间与潮汐表，只保留一个与场景时间一致的最低潮倒计时。",
                )
            )

    # 与上一章结尾核对：只对较长的连续原文重合报警，避免把合理呼应误判为重复。
    previous_chapters = _previous_chapters(session, project.id, chapter)
    overlap_info = {"max_overlap": 0}
    if previous_chapters:
        prev_version = review_service.get_current_content_version(session, previous_chapters[0])
        prev_text = (prev_version.content_md or "") if prev_version else ""
        overlap_len, overlap_text = _longest_opening_overlap(prev_text, draft, window=10)
        overlap_info["max_overlap"] = overlap_len
        if overlap_len >= 10:
            issues.append(
                _issue(
                    "chapter_opening_repeat",
                    "major" if overlap_len >= 16 else "minor",
                    "continuity",
                    f"本章开头与上一章结尾有 {overlap_len} 个连续汉字重合，疑似重复上一章已经发生的情节。",
                    evidence=overlap_text[:100],
                    suggestion="本章应从上一章结束时的新状态继续推进；如只是回扣，改为概述或换成新的动作，不要重演上一章结尾。",
                )
            )

    stats = {
        "anchor_context_chars": sum(len(" ".join(item.get("sentences") or [])) for item in sources),
        "known_names": len(names),
        "year_claims": len(draft_claims),
        "year_conflicts": len(conflicts),
        "tide_absolute_times": len(tide["absolute_keys"]),
        "tide_relative_times": len(tide["relative_keys"]),
        "opening_overlap": overlap_info["max_overlap"],
    }
    return issues, stats