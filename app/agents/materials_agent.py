from __future__ import annotations

import json
from typing import Any

from app.models import Chapter, Project
from app.services.prompt_registry_service import get_prompt

POLISH_PROMPT_VERSION = "polish_v1"
POLISH_AGENT_NAME = "materials_polish_agent"

DEFAULT_SYSTEM_PROMPT = """你是长篇小说正文润色引擎。请在完全保留原意、情节、人物关系、设定、事件顺序和章末钩子的前提下，对当前章节做一次完整润色，输出完整润色后的正文。
润色目标：去掉赘余、重复和生硬表达，让叙述更顺、更有画面感，让对话更符合人物身份，保持原有段落节奏和叙事视角。
如果提供了“润色风格参考”或风格模板、个人范文，只学习其句式、节奏、氛围和表达方式，不得照搬其中的情节、人物、设定或原句。
不要扩写新剧情，不要改变事实，不要输出解释、修改说明、标题、审稿报告或 Markdown 代码块。"""


class MaterialsAgent:
    name = POLISH_AGENT_NAME
    prompt_version = POLISH_PROMPT_VERSION

    @staticmethod
    def build_polish_messages(
        project: Project,
        chapter: Chapter,
        draft: str,
        blueprint: dict[str, Any],
        *,
        instruction: str | None = None,
        material_context: str = "",
        continuity_context: str = "暂无已确认的跨章事实。",
    ) -> list[dict[str, str]]:
        system = get_prompt("polish_system", DEFAULT_SYSTEM_PROMPT)

        material_block = material_context.strip() or (
            "本次未选用润色模板。请按通用出版级标准润色：保持原意，改掉赘余、重复、生硬对话和不清晰指代，让语言更顺、更有画面感。"
        )
        instruction_block = (instruction or "").strip() or (
            "通读全章做一次整体润色：优先处理重复用词、拖沓句、生硬对话和不清晰的指代，让语言更顺、更有画面感；保留作者原有的叙事风格。"
        )
        blueprint_block = (
            json.dumps(blueprint, ensure_ascii=False, indent=2)
            if blueprint
            else "（未提供施工蓝图，请以正文现有内容为准，不新增或改动剧情。）"
        )
        user = f"""作品：{project.title}
题材：{project.genre or '未指定'}
风格指南：{project.style_guide or '未指定'}
章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》

连续性上下文：
{continuity_context}

{material_block}

作者润色要求：
{instruction_block}

施工蓝图（仅用于核对不得改动的事实）：
{blueprint_block}

待润色正文：
{draft}

请输出完整的润色后正文，只输出正文本身。"""
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]