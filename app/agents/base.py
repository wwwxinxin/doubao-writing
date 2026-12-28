from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.llm.gateway import LLMGateway

_CJK_CHAR_RE = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3001-\u303f\uff01-\uff5e]"
)
_LATIN_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
DATE_REQUIREMENT_RE = re.compile(
    r"日期|几号|(?:星期|礼拜)[一二三四五六日天]|"
    r"[0-9一二三四五六七八九十]{1,3}月[0-9一二三四五六七八九十]{1,3}[日号]"
)
CALENDAR_ANCHOR_RE = re.compile(
    r"(?:\d{4}\s*年\s*)?(?:\d{1,2}|[一二三四五六七八九十]{1,3})月"
    r"(?:\d{1,2}|[一二三四五六七八九十]{1,3})[日号]|"
    r"\d{4}[-/]\d{1,2}[-/]\d{1,2}"
)


def build_date_anchor_guard(
    blueprint: dict[str, Any] | None,
    continuity_context: str = "",
) -> str:
    """生成“日期锚点约束”提示。

    当蓝图要求具体日期/星期，但蓝图本身与连续性上下文都没有可核对的
    “月-日”或完整日期锚点时，禁止正文/修复凭空编造日历日期，并禁止审稿
    仅因相对时间未换算成具体日期就判 blocker/major。
    """
    serialized_blueprint = json.dumps(blueprint or {}, ensure_ascii=False)
    if not DATE_REQUIREMENT_RE.search(serialized_blueprint):
        return ""
    if CALENDAR_ANCHOR_RE.search(serialized_blueprint):
        return ""
    if CALENDAR_ANCHOR_RE.search(continuity_context or ""):
        return ""
    return (
        "\n\n【日期锚点约束（最高优先级）】\n"
        "本章蓝图涉及具体日期或星期要求，但已批准的蓝图与连续性上下文都没有提供"
        "可核对的“月-日”或完整日期锚点。正文、审稿与修复必须遵守：\n"
        "1. 不得自行编造公历日期、农历日期或星期；涉及“明天/次日”等时点时，"
        "直接用相对时间表达即可，不视为未落实蓝图；\n"
        "2. 审稿不得仅因正文使用相对时间、没有换算成具体日历日期就判 "
        "blocker 或 major；最多记为 minor，并建议作者补充日期锚点；\n"
        "3. 修复时不得凭空补造具体日期；如审稿意见要求补某个日历日期或星期，"
        "不得服从该要求，改为保留相对时间并修复其他问题。"
    )


def count_text_words(text: str) -> int:
    """与应用正文 word_count 一致：中文汉字/标点 + 英文数字词。"""
    value = text or ""
    return len(_CJK_CHAR_RE.findall(value)) + len(_LATIN_WORD_RE.findall(value))


def blueprint_word_bounds(blueprint: dict[str, Any] | None) -> tuple[int, int] | None:
    """读取蓝图中的目标字数区间 [min, max]。"""
    if not isinstance(blueprint, dict):
        return None
    raw = blueprint.get("target_word_count")
    if raw is None:
        return None
    if isinstance(raw, dict):
        raw = [raw.get("min", raw.get("min_words")), raw.get("max", raw.get("max_words"))]
    if isinstance(raw, str):
        raw = [int(item) for item in re.findall(r"\d+", raw)]
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        try:
            low, high = int(raw[0]), int(raw[1])
        except (TypeError, ValueError):
            return None
        if low <= 0 or high <= 0 or high < low:
            return None
        return low, high
    return None


def resolve_word_bounds(
    blueprint: dict[str, Any] | None,
    chapter: Any = None,
    project: Any = None,
    *,
    allow_fallback: bool = True,
) -> tuple[int, int] | None:
    bounds = blueprint_word_bounds(blueprint)
    if bounds is not None:
        return bounds
    if not allow_fallback:
        return None
    target = None
    if chapter is not None:
        target = getattr(chapter, "target_words", None)
    if not target and project is not None:
        target = getattr(project, "chapter_target_words", None)
    if target:
        try:
            value = int(target)
        except (TypeError, ValueError):
            return None
        if value > 0:
            return max(100, int(round(value * 0.85))), int(round(value * 1.15))
    return None


def render_draft_length_constraint(bounds: tuple[int, int] | None) -> str:
    if bounds is None:
        return ""
    low, high = bounds
    target = int(round((low + high) / 2))
    return f"""
【篇幅硬约束】
本章正文按“汉字+中文标点+英文数字词”统计，必须控制在 {low}–{high} 字之间（建议约 {target} 字），绝对不得超过 {high} 字。
动笔前先按场景分配篇幅；写完后自查，如超长必须删减重复描写、次要动作与解释性句子，但不得删除蓝图规定的必写事件、关键线索和章末钩子。"""


def render_fix_length_constraint(bounds: tuple[int, int] | None, current_words: int) -> str:
    if bounds is None:
        return ""
    low, high = bounds
    target = int(round((low + high) / 2))
    return f"""
【篇幅硬约束】
修复后的完整正文按“汉字+中文标点+英文数字词”统计，必须控制在 {low}–{high} 字之间（建议约 {target} 字），绝对不得超过 {high} 字。当前正文约 {current_words} 字。
如当前超长，请优先压缩重复描写、次要动作与解释性句子，但必须保留全部必写事件、关键证据、人物动机和章末钩子；如不足，只补足必要细节，不得新增蓝图外重大设定。"""


def render_compress_length_constraint(bounds: tuple[int, int] | None, current_words: int) -> str:
    if bounds is None:
        return ""
    low, high = bounds
    margin = max(20, int(round((high - low) * 0.15)))
    safe_high = max(low, high - margin)
    safe_target = int(round((low + safe_high) / 2))
    need_cut = max(0, current_words - safe_high)
    return f"""
【篇幅硬约束】
输出完整正文按“汉字+中文标点+英文数字词”统计，必须控制在 {low}–{high} 字之间，绝对不得超过 {high} 字。为一次压到位，本次压缩目标为 {low}–{safe_high} 字（建议约 {safe_target} 字），当前待压缩正文约 {current_words} 字，至少需要再删减约 {need_cut} 字。
允许改写啰嗦句子、合并段落和删减内容使表达更紧凑，但不得新增蓝图之外的情节、设定、人物、对话或心理描写，不得改变事件顺序、关键证据、人物动机和章末钩子；优先删除重复的环境/动作/心理描写、次要动作、解释性句子与同义反复。"""


@dataclass
class AgentResult:
    content: str
    structured: dict[str, Any] | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    prompt_version: str = "v1"


class BaseAgent:
    name: str = "base"
    prompt_version: str = "v1"

    def __init__(self, llm: LLMGateway) -> None:
        self.llm = llm