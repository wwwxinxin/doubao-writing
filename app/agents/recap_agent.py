from __future__ import annotations

import re

from app.models import Chapter
from app.services.prompt_registry_service import get_prompt

RECAP_PROMPT_VERSION = "recap_v1"

DEFAULT_SYSTEM_PROMPT = """你是长篇小说的章节回顾整理器。
只依据当前章节正文，提炼后续写作必须记住的关键推进、状态变化和伏笔操作。
不要编造正文中没有的信息，不要复述大段原文，不要输出标题、寒暄或 JSON。"""


class RecapAgent:
    name = "recap_agent"
    prompt_version = RECAP_PROMPT_VERSION

    @staticmethod
    def build_messages(chapter: Chapter, content: str) -> list[dict[str, str]]:
        system = get_prompt("recap_system", DEFAULT_SYSTEM_PROMPT)

        user = f"""当前章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》

正文：
{content}

请输出 3-6 条简洁的 Markdown 无序列表，总长度控制在 500 个汉字以内。优先覆盖：
- 本章核心事件与因果推进；
- 人物位置、目标、关系、伤势、持有物、能力等实际变化；
- 伏笔的埋设、推进或回收；
- 章末悬而未决的紧迫状态。

每条应能脱离上下文理解，避免“本章讲述了……”这类空话。"""

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def normalize_recap(text: str) -> str:
        recap = (text or "").strip()
        if not recap:
            return ""

        fence_match = re.fullmatch(
            r"```(?:markdown|md|text)?\s*(.*?)\s*```",
            recap,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if fence_match:
            recap = fence_match.group(1).strip()

        lines = recap.splitlines()
        first_line = lines[0].strip() if lines else ""
        if re.fullmatch(
            r"(?:#{1,6}\s*)?(?:章节)?回顾(?:草稿|摘要)?\s*[:：]?",
            first_line,
        ):
            recap = "\n".join(lines[1:]).strip()

        if len(recap) > 4000:
            recap = recap[:3999].rstrip() + "…"
        return recap
