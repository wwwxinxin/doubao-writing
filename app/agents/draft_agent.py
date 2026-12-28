from __future__ import annotations

import json
from typing import Any

from app.agents.base import (
    build_date_anchor_guard,
    render_draft_length_constraint,
    resolve_word_bounds,
)
from app.models import Chapter, Project
from app.services.prompt_registry_service import get_prompt

DRAFT_PROMPT_VERSION = "draft_v5"

DEFAULT_SYSTEM_PROMPT = """你是长篇小说正文生成引擎。
请严格依据已批准的章节施工蓝图生成可直接阅读的小说正文，不要输出大纲、解释、创作说明或 Markdown 代码块。
要求：
1. 按蓝图中的场景顺序推进，完成必须发生的事件；
2. 用动作、对话、细节和人物心理呈现冲突，避免流水账；
3. 保持人物动机、称谓、时间线和世界观一致；
4. 不提前揭示蓝图禁止揭示的信息，不新增会破坏后续章节的重大设定；
5. 结尾落实章末钩子；
6. 输出 Markdown 正文，可使用自然段和场景分隔，但不要输出章节标题；
7. 严格遵守用户消息给出的【篇幅硬约束】与蓝图目标字数区间，不得超写；如篇幅与细节冲突，优先删减次要描写和重复解释，保留必写事件与章末钩子；
8. 严格服从连续性上下文中的【时间线与数字锚点】：日期、年份、年龄、失踪/相识年数、潮汐与时刻必须与锚点一致；不得自行换算农历/公历/星期，锚点没有给出换算时只用相对时间或模糊表述；若蓝图要求具体日期但蓝图与锚点都没有可核对的“月-日”或完整日期，绝不得编造日历日期，按【日期锚点约束】用相对时间表达；不得重写上一章已经发生的事件，也不得在章首重复上一章结尾；
9. 严格服从连续性上下文中的【角色认知边界】：角色只能依据自己“知道”和合理“怀疑”的信息行动；不得让角色提前知道其“不知道”的秘密或线索；如本章需要让角色获知新信息，必须在正文中写清可信来源，不得用旁白直接补设定。"""


class DraftAgent:
    name = "draft_agent"
    prompt_version = DRAFT_PROMPT_VERSION

    @staticmethod
    def build_messages(
        project: Project,
        chapter: Chapter,
        blueprint: dict[str, Any],
        l1_markdown: str,
        l2_markdown: str,
        continuity_context: str = "暂无已确认的跨章事实。",
    ) -> list[dict[str, str]]:
        blueprint_text = json.dumps(blueprint, ensure_ascii=False, indent=2)
        bounds = resolve_word_bounds(blueprint, chapter, project)
        length_constraint = render_draft_length_constraint(bounds)
        date_guard = build_date_anchor_guard(blueprint, continuity_context)

        system = get_prompt("draft_system", DEFAULT_SYSTEM_PROMPT)

        user = f"""作品信息：
书名：{project.title}
题材：{project.genre or '未指定'}
风格：{project.style_guide or '未指定'}

L1 总纲：
{l1_markdown}

L2 卷纲：
{l2_markdown}

连续性上下文：
{continuity_context}{date_guard}

当前章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》
章节规划：
{chapter.summary or '无'}

已批准施工蓝图：
{blueprint_text}
{length_constraint}

请生成本章正文。"""

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def build_continue_messages(
        project: Project,
        chapter: Chapter,
        blueprint: dict[str, Any],
        l1_markdown: str,
        l2_markdown: str,
        existing_content: str,
        continuity_context: str = "暂无已确认的跨章事实。",
    ) -> list[dict[str, str]]:
        messages = DraftAgent.build_messages(
            project=project,
            chapter=chapter,
            blueprint=blueprint,
            l1_markdown=l1_markdown,
            l2_markdown=l2_markdown,
            continuity_context=continuity_context,
        )
        prefix = (existing_content or "").strip()
        messages[-1]["content"] += f"""

以下是本章上一次中断时已经生成的片段：
{prefix}

请从该片段的最后继续生成后续正文。要求：
1. 不要重复、改写或概括已有片段；
2. 直接输出需要追加的后续正文；
3. 保持人称、时态、场景、语气和段落衔接一致；
4. 继续完成蓝图中尚未发生的事件，并落实章末钩子。"""
        return messages
