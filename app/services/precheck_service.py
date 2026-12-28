from __future__ import annotations

import json
import re
from typing import Any

from sqlmodel import Session, select

from app.agents.base import blueprint_word_bounds, count_text_words
from app.models import Chapter, Project
from app.services import fact_service, generation_settings_service, timeline_anchor_service

SEVERITY_ORDER = {"blocker": 0, "major": 1, "minor": 2}

TITLE_NUMBER_PREFIX_RE = re.compile(r"^\s*第\s*[0-9一二三四五六七八九十百千零两]+\s*[章回节卷]")
TITLE_HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
META_REGEX_PATTERNS: list[tuple[str, str]] = [
    ("作为AI", r"作为\s*(?:一个|一名)?\s*(?:AI|人工智能|语言模型|大模型|AI\s*助手)"),
    ("以下是正文", r"(?:以下|下面)\s*(?:是|为)\s*[^。\n]{0,10}(?:正文|章节内容|小说正文)"),
    ("根据蓝图", r"根据\s*(?:已批准的)?\s*(?:施工)?\s*蓝图"),
    ("系统指令", r"(?:系统指令|system\s*prompt|提示词工程)\s*[:：]"),
    ("AI标记", r"</?think>|```|\[/?INST\]|<\|im_start\|>|<\|im_end\|>"),
]
BLUEPRINT_KEY_RE = re.compile(
    r'"(chapter_end_hook|foreshadow_ops|expected_state_changes|character_arcs|scene_no|target_word_count|blueprint|foreshadow_key)"\s*:'
)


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


def _compact(text: str, limit: int = 160) -> str:
    value = re.sub(r"\s+", " ", text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _blueprint_ops(blueprint: dict[str, Any]) -> list[dict[str, Any]]:
    raw = blueprint.get("foreshadow_ops") if isinstance(blueprint, dict) else None
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _op_name(item: dict[str, Any]) -> str:
    value = str(item.get("operation") or item.get("op") or "").strip().lower()
    mapping = {
        "plant": "plant",
        "埋设": "plant",
        "埋": "plant",
        "advance": "advance",
        "推进": "advance",
        "payoff": "recover",
        "recover": "recover",
        "回收": "recover",
        "兑现": "recover",
        "resolve": "recover",
        "解决": "recover",
    }
    return mapping.get(value, value)


def _op_key(item: dict[str, Any]) -> str:
    for name in ("foreshadow_key", "foreshadow_id", "key", "id"):
        value = str(item.get(name) or "").strip()
        if value:
            return value
    return ""


def _op_title(item: dict[str, Any]) -> str:
    for name in ("foreshadow_title", "title", "name"):
        value = str(item.get(name) or "").strip()
        if value:
            return value
    return ""


def _prior_blueprint_foreshadows(
    session: Session,
    project_id: str,
    chapter_id: str,
    chapter_no: int,
) -> list[dict[str, Any]]:
    """从更早章节已批准的蓝图 plant 操作补齐已知伏笔，避免尚未提取事实时误报未配对。"""
    chapters = session.exec(
        select(Chapter)
        .where(
            Chapter.project_id == project_id,
            Chapter.chapter_no < chapter_no,
            Chapter.id != chapter_id,
        )
        .order_by(Chapter.chapter_no)
    ).all()
    entries: list[dict[str, Any]] = []
    for prev in chapters:
        try:
            blueprint = json.loads(prev.blueprint_json or "{}")
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(blueprint, dict):
            continue
        for index, item in enumerate(_blueprint_ops(blueprint), start=1):
            if _op_name(item) != "plant":
                continue
            content = str(item.get("content") or "").strip()
            key = _op_key(item)
            title = _op_title(item) or content
            if not key and not title:
                continue
            entries.append(
                {
                    "key": key or f"blueprint:{prev.chapter_no}:{index}",
                    "title": title,
                    "content": content,
                    "status": "open",
                    "planted_chapter_no": prev.chapter_no,
                    "latest_chapter_no": prev.chapter_no,
                    "source": "blueprint",
                }
            )
    return entries


def _normalize_match_text(text: str) -> str:
    return re.sub(r"[\s，。、！？；：,.!?;:\"'“”‘’（）()《》〈〉【】\[\]—\-…]+", "", text.lower())


def _char_bigrams(text: str) -> set[str]:
    clean = _normalize_match_text(text)
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[index : index + 2] for index in range(len(clean) - 1)}


def _known_foreshadows_before_chapter(
    overview: dict[str, Any], chapter_no: int
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_key: dict[str, dict[str, Any]] = {}
    by_title: dict[str, dict[str, Any]] = {}
    for item in overview.get("foreshadows") or []:
        key = str(item.get("key") or "").strip()
        title = str(item.get("title") or "").strip()
        if not key and not title:
            continue
        prior_events = []
        for event in item.get("events") or []:
            event_no = event.get("chapter_no")
            if event_no is None or int(event_no) < chapter_no:
                prior_events.append(event)
        if not prior_events:
            continue
        status = "open"
        for event in prior_events:
            op = str(event.get("operation") or "").strip().lower()
            if op == "recover":
                status = "recovered"
            elif op == "advance" and status != "recovered":
                status = "advanced"
        entry = {
            "key": key,
            "title": title,
            "status": status,
            "planted_chapter_no": item.get("planted_chapter_no"),
            "latest_chapter_no": item.get("latest_chapter_no"),
        }
        if key:
            by_key[key.lower()] = entry
        if title:
            by_title[title.lower()] = entry
    return by_key, by_title


def _match_foreshadow(
    op: dict[str, Any],
    by_key: dict[str, dict[str, Any]],
    by_title: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any] | None, str, str]:
    key = _op_key(op)
    title = _op_title(op)
    content = str(op.get("content") or "").strip()
    if key and key.lower() in by_key:
        return by_key[key.lower()], "key", key
    if title and title.lower() in by_title:
        return by_title[title.lower()], "title", title
    # 模型有时只写内容；若内容明确包含已有伏笔标题，也视为可配对，减少误报。
    probe_text = _normalize_match_text(" ".join(part for part in (title, content) if part))
    for known_title, entry in by_title.items():
        known_text = _normalize_match_text(
            " ".join(part for part in (known_title, entry.get("content") or "") if part)
        )
        if not probe_text or not known_text:
            continue
        if probe_text in known_text or known_text in probe_text:
            return entry, "title", known_title
    # 无显式 key/title 时，用字符二元组（bigram）重叠度做保守模糊匹配：
    # 至少共享 2 个连续字符片段即视为指向已有伏笔；多条候选同分时按章节顺序取
    # 最早的一条，避免“同时推进多条旧线索”的概括性 advance 被误报为未配对。
    probe_bigrams = _char_bigrams(" ".join(part for part in (title, content) if part))
    if probe_bigrams:
        scored: list[tuple[int, int, str, dict[str, Any]]] = []
        for known_title, entry in by_title.items():
            known_bigrams = _char_bigrams(
                " ".join(part for part in (known_title, entry.get("content") or "") if part)
            )
            shared = len(probe_bigrams & known_bigrams)
            if shared >= 2:
                chapter_ref = entry.get("planted_chapter_no")
                scored.append(
                    (
                        shared,
                        -int(chapter_ref) if isinstance(chapter_ref, int) else 0,
                        known_title,
                        entry,
                    )
                )
        if scored:
            scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
            return scored[0][3], "content_fuzzy", scored[0][2]
    return None, "", key or title or content


def _check_foreshadow_ops(
    overview: dict[str, Any],
    blueprint: dict[str, Any],
    chapter_no: int,
    plant_quota: int,
    blueprint_known: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    issues: list[dict[str, str]] = []
    ops = _blueprint_ops(blueprint)
    by_key, by_title = _known_foreshadows_before_chapter(overview, chapter_no)
    blueprint_known_count = 0
    for entry in blueprint_known or []:
        key = str(entry.get("key") or "").strip().lower()
        title = str(entry.get("title") or "").strip().lower()
        if not key and not title:
            continue
        if key and key in by_key:
            continue
        if not key and title in by_title:
            continue
        if title and title in by_title:
            key_entry = by_title[title]
            if key:
                by_key.setdefault(key, key_entry)
            continue
        by_key.setdefault(key or title, entry)
        if title:
            by_title.setdefault(title, entry)
        blueprint_known_count += 1
    current_plant_keys = {
        _op_key(item).lower()
        for item in ops
        if _op_name(item) == "plant" and _op_key(item)
    }
    plant_count = 0
    invalid_count = 0
    matched_count = 0
    unmatched_count = 0
    recovered_refs: set[str] = set()

    for index, item in enumerate(ops, start=1):
        op_name = _op_name(item)
        label = f"第 {index} 条伏笔操作（{op_name or '未写 operation'}）"
        if op_name not in {"plant", "advance", "recover"}:
            invalid_count += 1
            issues.append(
                _issue(
                    "foreshadow_operation_invalid",
                    "minor",
                    "foreshadow",
                    f"{label} 的 operation 无法识别。",
                    evidence=_compact(str(item.get("content") or ""), 120),
                    suggestion="将 operation 改为 plant / advance / recover。",
                )
            )
            continue
        if op_name == "plant":
            plant_count += 1
            continue
        matched, how, ref = _match_foreshadow(item, by_key, by_title)
        if matched is None and _op_key(item).lower() in current_plant_keys:
            matched = {"key": _op_key(item), "status": "open", "title": _op_title(item)}
            how = "same_chapter_plant"
        if matched is None:
            unmatched_count += 1
            severity = "major" if op_name == "recover" else "major"
            issues.append(
                _issue(
                    "foreshadow_id_unmatched",
                    severity,
                    "foreshadow",
                    f"{label} 未能与已有伏笔配对（{'回收' if op_name == 'recover' else '推进'} {ref or '未提供 ID/标题'}）。",
                    evidence=_compact(str(item.get("content") or ""), 120),
                    suggestion="在蓝图的 foreshadow_ops 中填写已有伏笔的 foreshadow_key 或 title；若这是新伏笔，请先新建 plant 操作。",
                )
            )
            continue
        if matched.get("status") == "recovered":
            if matched.get("key") in recovered_refs:
                unmatched_count += 1
                issues.append(
                    _issue(
                        "foreshadow_duplicate_after_recover",
                        "minor",
                        "foreshadow",
                        f"{label} 再次操作已在更早章节回收的伏笔「{matched.get('title') or matched.get('key')}」。",
                        evidence=_compact(str(item.get("content") or ""), 120),
                        suggestion="确认是否要新开一条伏笔，或在正文中明确这是新的遗留线索。",
                    )
                )
                continue
            recovered_refs.add(matched.get("key"))
        matched_count += 1

    if plant_quota >= 0 and plant_count > plant_quota:
        issues.append(
            _issue(
                "foreshadow_plant_quota",
                "major",
                "foreshadow",
                f"本章蓝图计划新埋 {plant_count} 条伏笔，超过单章配额 {plant_quota} 条。",
                evidence=f"foreshadow_ops 中 plant 操作 {plant_count} 条",
                suggestion="删减次要伏笔，或把部分伏笔并入已有线索，避免读者记忆负担过重。",
            )
        )

    return issues, {
        "ops_total": len(ops),
        "plant_count": plant_count,
        "matched_count": matched_count,
        "unmatched_count": unmatched_count,
        "invalid_count": invalid_count,
        "quota": plant_quota,
        "known_before_chapter": len(by_key) or len(by_title),
        "blueprint_known_before_chapter": blueprint_known_count,
    }


def _check_title(
    session: Session,
    project: Project,
    chapter: Chapter,
    blueprint: dict[str, Any],
    draft_text: str,
    title_max_chars: int,
) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    blueprint_title = str((blueprint or {}).get("title") or "").strip()
    effective_title = blueprint_title or str(chapter.title or "").strip()

    if not effective_title:
        issues.append(
            _issue(
                "title_missing",
                "major",
                "blueprint",
                "章节标题为空，蓝图与目录都会缺少可识别标题。",
                suggestion="在蓝图 title 或章节标题中填写一个不与前文章节重复的标题。",
            )
        )
    else:
        if len(effective_title) > title_max_chars:
            issues.append(
                _issue(
                    "title_too_long",
                    "minor",
                    "blueprint",
                    f"章节标题 {len(effective_title)} 字，超过建议上限 {title_max_chars} 字。",
                    evidence=_compact(effective_title, 120),
                    suggestion=f"把标题压缩到 {title_max_chars} 字以内，保留最关键的动作或悬念。",
                )
            )
        if "\n" in effective_title or "\r" in effective_title:
            issues.append(
                _issue(
                    "title_multiline",
                    "minor",
                    "blueprint",
                    "章节标题包含换行。",
                    evidence=_compact(effective_title, 120),
                    suggestion="标题保持单行，副标题可放到摘要或场景中。",
                )
            )
        if TITLE_HEADING_RE.search(effective_title):
            issues.append(
                _issue(
                    "title_markdown",
                    "minor",
                    "blueprint",
                    "章节标题包含 Markdown 标题井号。",
                    evidence=_compact(effective_title, 120),
                    suggestion="去掉 # 标记，目录会自动补齐章节编号和格式。",
                )
            )
        if TITLE_NUMBER_PREFIX_RE.search(effective_title):
            issues.append(
                _issue(
                    "title_number_prefix",
                    "minor",
                    "blueprint",
                    "章节标题重复写了“第 N 章”编号前缀。",
                    evidence=_compact(effective_title, 120),
                    suggestion="去掉编号前缀，仅保留章节标题正文；章节号由系统统一显示。",
                )
            )
        similar = session.exec(
            select(Chapter).where(
                Chapter.project_id == project.id,
                Chapter.id != chapter.id,
                Chapter.title == effective_title,
            )
        ).all()
        if similar:
            other_nos = "、".join(str(item.chapter_no) for item in similar[:3])
            issues.append(
                _issue(
                    "title_duplicate",
                    "minor",
                    "blueprint",
                    f"章节标题与已有第 {other_nos} 章标题重复。",
                    evidence=_compact(effective_title, 120),
                    suggestion="换一个能区分本章核心事件的标题，避免目录混淆。",
                )
            )

    first_line = next((line.strip() for line in draft_text.splitlines() if line.strip()), "")
    if first_line:
        if re.match(r"^#{1,6}\s+", first_line) or TITLE_NUMBER_PREFIX_RE.match(first_line):
            issues.append(
                _issue(
                    "draft_heading_leak",
                    "major",
                    "prose",
                    "正文开头包含章节标题或 Markdown 标题标记，与“正文不输出标题”的约定冲突。",
                    evidence=_compact(first_line, 120),
                    suggestion="删除正文第一行的标题编号/井号，直接从场景或正文段落开始。",
                )
            )
    return issues


def _check_words(
    draft_text: str,
    forbidden_words: list[str],
    meta_phrases: list[str],
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    issues: list[dict[str, str]] = []
    lower_draft = draft_text.lower()
    forbidden_hits: list[dict[str, str]] = []
    seen_codes: set[str] = set()

    def add_hit(code: str, severity: str, category: str, description: str, evidence: str, suggestion: str) -> None:
        if code in seen_codes:
            return
        seen_codes.add(code)
        issues.append(
            _issue(code, severity, category, description, evidence=_compact(evidence, 120), suggestion=suggestion)
        )

    for word in forbidden_words:
        if not word.strip():
            continue
        pos = lower_draft.find(word.lower())
        if pos >= 0:
            forbidden_hits.append({"word": word, "count": lower_draft.count(word.lower())})
            snippet = draft_text[max(0, pos - 18) : pos + len(word) + 18]
            add_hit(
                f"forbidden_word:{word}",
                "minor",
                "prose",
                f"命中作者配置的禁用词「{word}」。",
                snippet,
                "结合上下文换成更具体的动作、细节或符合人物口吻的表达；如属角色固定用语可在设置里移除该词。",
            )

    meta_hits: list[str] = []
    for phrase in meta_phrases:
        cleaned = phrase.strip()
        if not cleaned:
            continue
        pos = lower_draft.find(cleaned.lower())
        if pos >= 0:
            meta_hits.append(cleaned)
            add_hit(
                f"meta_phrase:{cleaned}",
                "major",
                "other",
                f"正文中出现疑似元叙述/提示词泄漏：「{cleaned}」。",
                draft_text[max(0, pos - 20) : pos + len(cleaned) + 20],
                "删除创作说明、提示词或对读者解释写作意图的句子，把信息改写为场景内动作或对白。",
            )

    for label, pattern in META_REGEX_PATTERNS:
        match = re.search(pattern, draft_text, flags=re.IGNORECASE)
        if match:
            meta_hits.append(label)
            start, end = match.span()
            add_hit(
                f"meta_regex:{label}",
                "major",
                "other",
                f"正文中出现疑似元叙述/模型标记：{label}。",
                draft_text[max(0, start - 20) : end + 20],
                "删除模型标记、代码围栏或创作说明，只保留小说正文。",
            )

    blueprint_match = BLUEPRINT_KEY_RE.search(draft_text)
    if blueprint_match:
        meta_hits.append(blueprint_match.group(1))
        start, end = blueprint_match.span()
        add_hit(
            "meta_blueprint_key",
            "major",
            "other",
            f"正文中疑似泄漏施工蓝图字段：{blueprint_match.group(0)}。",
            draft_text[max(0, start - 20) : end + 20],
            "删除蓝图 JSON 字段名，把对应事件改写为小说场景内容。",
        )

    return issues, {
        "forbidden_hits": forbidden_hits,
        "meta_hits": sorted(set(meta_hits)),
    }


def _check_length(
    draft_text: str,
    blueprint: dict[str, Any],
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """按蓝图目标字数区间做确定性篇幅检查，避免只依赖模型审稿发现超长/过短。"""
    words = count_text_words(draft_text)
    bounds = blueprint_word_bounds(blueprint)
    if bounds is None:
        return [], {"word_count": words, "target_range": None}
    low, high = bounds
    issues: list[dict[str, str]] = []
    if words > high:
        overflow = words - high
        # 明显超出上限（超过上限 10%）计为 major，直接阻断通过并进入自动修复；
        # 轻微超出只记为 minor，避免硬性卡 1–2 个字导致无限修复循环。
        severity = "major" if words > int(high * 1.1) else "minor"
        issues.append(
            _issue(
                "word_count_over_limit",
                severity,
                "pacing",
                f"正文按应用口径约 {words} 字，超过蓝图目标上限 {high} 字（超出 {overflow} 字）。",
                evidence=f"目标区间 {low}–{high} 字，实际约 {words} 字",
                suggestion=(
                    f"压缩重复描写、次要动作和解释性句子，把正文控制在 {high} 字以内，"
                    "同时保留蓝图必写事件、关键线索和章末钩子。"
                ),
            )
        )
    # 只做“超上限”确定性提醒；过短由模型审稿判断，避免对短测试稿/大纲片段产生噪音。
    return issues, {"word_count": words, "target_range": [low, high]}


def _check_structural(draft_text: str) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """确定性结构检查：重复段落与未闭合引号。"""
    issues: list[dict[str, str]] = []
    text = draft_text or ""

    paragraphs: dict[str, int] = {}
    first_seen: dict[str, str] = {}
    duplicates = 0
    for raw in re.split(r"\n\s*\n|\n", text):
        clean = re.sub(r"\s+", "", raw or "")
        if len(clean) < 40:
            continue
        if clean in paragraphs:
            duplicates += 1
            if duplicates <= 3:
                issues.append(
                    _issue(
                        "duplicate_paragraph",
                        "major",
                        "prose",
                        f"正文出现整段重复（与前面段落逐字相同，共 {len(clean)} 字）。",
                        evidence=_compact(first_seen.get(clean, ""), 140),
                        suggestion="删除重复段落，只保留其中一处；若是刻意回环，改成有变化的短句呼应。",
                    )
                )
            paragraphs[clean] += 1
        else:
            paragraphs[clean] = 1
            first_seen[clean] = raw

    open_double = text.count("“")
    close_double = text.count("”")
    open_corner = text.count("「")
    close_corner = text.count("」")
    if open_double != close_double:
        issues.append(
            _issue(
                "quote_unbalanced",
                "major",
                "prose",
                f"中文双引号未成对：左引号“ {open_double} 个，右引号” {close_double} 个。",
                evidence=_compact(text[max(0, text.rfind("“") - 12) : text.rfind("“") + 40], 160),
                suggestion="补齐或删除缺失的引号，确保每段对白引号成对闭合。",
            )
        )
    if open_corner != close_corner:
        issues.append(
            _issue(
                "quote_unbalanced",
                "minor",
                "prose",
                f"中文直角引号未成对：左引号「 {open_corner} 个，右引号」 {close_corner} 个。",
                evidence=_compact(text[max(0, text.rfind("「") - 12) : text.rfind("「") + 40], 160),
                suggestion="补齐或删除缺失的直角引号。",
            )
        )
    return issues, {
        "duplicate_paragraphs": duplicates,
        "double_quotes": [open_double, close_double],
        "corner_quotes": [open_corner, close_corner],
    }


def _strip_dialogue(text: str) -> str:
    return re.sub(r"“[^”]*”|「[^」]*」|\"[^\"]*\"", "", text or "")


def _check_pov(draft_text: str, blueprint: dict[str, Any]) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """按蓝图声明的第一/第三人称做保守的叙述视角漂移检查（忽略引号内对白）。"""
    pov_raw = " ".join(
        str(blueprint.get(key) or "")
        for key in ("pov", "narrative_pov", "viewpoint")
    )
    narration = _strip_dialogue(draft_text)
    sentences = [part.strip() for part in re.split(r"[。！？!?；;\n]+", narration) if part.strip()]
    first_sentences = [s for s in sentences if re.search(r"(^|[^们])我(?!们)", s) or "我们" in s]
    third_sentences = [
        s for s in sentences if re.search(r"(他们|她们|他|她)", s) and not re.search(r"其他", s)
    ]
    issues: list[dict[str, str]] = []
    drift = ""
    if "第一人称" in pov_raw and "第三人称" not in pov_raw:
        if len(third_sentences) >= 4 and len(third_sentences) > len(first_sentences) * 2:
            drift = (
                f"蓝图设定为第一人称，但去除对白后的叙述中有 {len(third_sentences)} 句使用第三人称，"
                f"第一人称仅 {len(first_sentences)} 句。"
            )
    elif "第三人称" in pov_raw and "第一人称" not in pov_raw:
        if len(first_sentences) >= 8 and len(first_sentences) > len(third_sentences) * 2:
            drift = (
                f"蓝图设定为第三人称，但去除对白后的叙述中有 {len(first_sentences)} 句转成第一人称“我”，"
                f"第三人称仅 {len(third_sentences)} 句。"
            )
    if drift:
        sample = ""
        if "第一人称" in pov_raw and "第三人称" not in pov_raw:
            sample = third_sentences[0]
        elif third_sentences:
            sample = first_sentences[0] if first_sentences else third_sentences[0]
        issues.append(
            _issue(
                "pov_drift",
                "major",
                "character",
                f"叙述视角疑似漂移：{drift}",
                evidence=_compact(sample, 160),
                suggestion="统一为蓝图声明的叙述视角；角色心理只能通过该视角可观察的动作、对白或内心活动呈现。",
            )
        )
    return issues, {
        "pov": _compact(pov_raw, 80),
        "first_person_sentences": len(first_sentences),
        "third_person_sentences": len(third_sentences),
        "drift": bool(drift),
    }


def run_prechecks(
    session: Session,
    project: Project,
    chapter: Chapter,
    draft_text: str,
    blueprint: dict[str, Any] | None = None,
    *,
    overview: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """本地审稿前置检查：确定性规则先跑一遍，减少模型审稿与 token 压力。"""
    config = generation_settings_service.get_precheck_config()
    if not config["enabled"]:
        return {
            "enabled": False,
            "issues": [],
            "stats": {
                "total": 0,
                "major": 0,
                "minor": 0,
                "suppressed": 0,
            },
        }

    blueprint_dict = blueprint if isinstance(blueprint, dict) else {}
    draft = draft_text or ""
    chapter_no = int(chapter.chapter_no or 1)
    if overview is None:
        overview = fact_service.build_continuity_overview(
            session,
            project.id,
            current_chapter_no=chapter_no,
        )

    issues: list[dict[str, str]] = []
    blueprint_known = _prior_blueprint_foreshadows(
        session, project.id, chapter.id, chapter_no
    )
    foreshadow_issues, foreshadow_stats = _check_foreshadow_ops(
        overview,
        blueprint_dict,
        chapter_no,
        int(config["foreshadow_plant_quota"]),
        blueprint_known=blueprint_known,
    )
    issues.extend(foreshadow_issues)
    issues.extend(
        _check_title(
            session,
            project,
            chapter,
            blueprint_dict,
            draft,
            int(config["title_max_chars"]),
        )
    )
    word_issues, word_stats = _check_words(
        draft,
        list(config["forbidden_words"]),
        list(config["meta_phrases"]),
    )
    issues.extend(word_issues)
    length_issues, length_stats = _check_length(draft, blueprint_dict)
    issues.extend(length_issues)
    timeline_issues, timeline_stats = timeline_anchor_service.run_timeline_prechecks(
        session, project, chapter, draft, blueprint_dict
    )
    issues.extend(timeline_issues)
    structural_issues, structural_stats = _check_structural(draft)
    issues.extend(structural_issues)
    pov_issues, pov_stats = _check_pov(draft, blueprint_dict)
    issues.extend(pov_issues)
    knowledge_issues: list[dict[str, str]] = []
    knowledge_stats: dict[str, Any] = {"boundaries_checked": 0, "violations": 0}
    try:
        from app.services import knowledge_service

        knowledge_issues, knowledge_stats = knowledge_service.run_knowledge_prechecks(
            session, project, chapter, draft, blueprint_dict
        )
    except Exception:  # noqa: BLE001 - 认知边界检查失败不能阻断审稿
        knowledge_issues = []
        knowledge_stats = {"boundaries_checked": 0, "violations": 0}
    issues.extend(knowledge_issues)

    # 同一 code 去重，保持严重度更高者在前；多条独立结构问题按描述区分保留。
    deduped: dict[str, dict[str, str]] = {}
    multi_instance_codes = {
        "duplicate_paragraph",
        "knowledge_boundary_violation",
        "quote_unbalanced",
        "pov_drift",
    }
    for issue in issues:
        code = issue.get("code") or issue.get("description") or ""
        if code in multi_instance_codes:
            key = f"{code}:{_compact(issue.get('description') or '', 80)}"
        else:
            key = code
        current = deduped.get(key)
        if current is None or SEVERITY_ORDER.get(issue["severity"], 9) < SEVERITY_ORDER.get(current["severity"], 9):
            deduped[key] = issue
    ordered = sorted(
        deduped.values(),
        key=lambda item: (SEVERITY_ORDER.get(item["severity"], 9), item.get("code", "")),
    )
    return {
        "enabled": True,
        "issues": ordered,
        "stats": {
            "total": len(ordered),
            "major": sum(1 for item in ordered if item["severity"] in {"blocker", "major"}),
            "minor": sum(1 for item in ordered if item["severity"] == "minor"),
            "foreshadow": foreshadow_stats,
            "word_hits": word_stats,
            "length": length_stats,
            "timeline": timeline_stats,
            "structural": structural_stats,
            "pov": pov_stats,
            "knowledge": knowledge_stats,
        },
    }