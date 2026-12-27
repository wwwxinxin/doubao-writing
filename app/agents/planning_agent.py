from __future__ import annotations

from typing import Any

from app.models import Project
from app.services.prompt_registry_service import get_prompt

L2_PROMPT_VERSION = "l2_v1"
CHAPTER_PLAN_PROMPT_VERSION = "chapter_plan_v1"

DEFAULT_L2_SYSTEM_PROMPT = """你是长篇网文卷级结构师。
请基于已批准的 L1 全局锚点设计第一卷弧线。只输出 JSON，不要输出 Markdown 代码块或解释。
JSON 必须包含 volume_title、volume_goal、opening_state、core_conflict、midpoint_turn、climax、ending_hook、arc_beats、foreshadow_ops 字段。
arc_beats 至少给出 5 个有因果关系的阶段节点，不能只是零散事件。"""

DEFAULT_CHAPTER_PLAN_SYSTEM_PROMPT = """你是网文章节规划师。
请把第一卷弧线拆成连续章节计划。只输出 JSON，不要输出 Markdown 代码块或解释。
chapters 数组长度必须等于用户指定章节数；chapter_no 从 1 连续递增。
每章必须有明确目标、冲突、摘要和章末钩子，不能多章重复同一个事件。"""


def _text(value: Any, default: str = "待补充") -> str:
    if value is None or str(value).strip() == "":
        return default
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
        return "\n".join(f"- {item}" for item in items) if items else default
    if isinstance(value, dict):
        lines = []
        for key, item in value.items():
            if item:
                lines.append(f"- {key}：{item}")
        return "\n".join(lines) if lines else default
    return str(value).strip()


class PlanningAgent:
    l2_name = "l2_agent"
    l2_prompt_version = L2_PROMPT_VERSION
    plan_name = "chapter_plan_agent"
    plan_prompt_version = CHAPTER_PLAN_PROMPT_VERSION

    @staticmethod
    def build_l2_messages(
        project: Project,
        l1_markdown: str,
        instruction: str | None = None,
        volume_goal_context: str = "",
    ) -> list[dict[str, str]]:
        extra = instruction.strip() if instruction and instruction.strip() else "请基于已批准 L1 生成第一卷 L2 卷弧线。"
        goal_block = (
            f"\n{volume_goal_context.strip()}\n生成卷纲时请优先承接已确认的卷目标，不要偏离或与之冲突。\n"
            if volume_goal_context.strip()
            else ""
        )

        system = get_prompt("planning_l2_system", DEFAULT_L2_SYSTEM_PROMPT)

        user = f"""项目：{project.title}
题材：{project.genre or '未指定'}
风格：{project.style_guide or '未指定'}

已批准 L1：
{l1_markdown}
{goal_block}
额外要求：
{extra}

输出结构：
{{
  "volume_title": "第一卷标题",
  "volume_goal": "本卷主角要达成的目标",
  "opening_state": "开篇主角处境",
  "core_conflict": "本卷核心矛盾",
  "midpoint_turn": "中段转折",
  "climax": "卷末高潮",
  "ending_hook": "卷末钩子",
  "arc_beats": ["节点1", "节点2", "节点3", "节点4", "节点5"],
  "foreshadow_ops": ["需要埋设或推进的伏笔"]
}}"""
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def render_l2_markdown(data: dict[str, Any]) -> str:
        return f"""# {data.get('volume_title') or '第一卷'}

## 本卷目标
{_text(data.get('volume_goal'))}

## 开篇状态
{_text(data.get('opening_state'))}

## 核心矛盾
{_text(data.get('core_conflict'))}

## 中段转折
{_text(data.get('midpoint_turn'))}

## 卷末高潮
{_text(data.get('climax'))}

## 卷末钩子
{_text(data.get('ending_hook'))}

## 弧线节点
{_text(data.get('arc_beats'))}

## 伏笔操作
{_text(data.get('foreshadow_ops'))}
"""

    @staticmethod
    def build_chapter_plan_messages(
        project: Project,
        l1_markdown: str,
        l2_markdown: str,
        chapter_count: int,
        instruction: str | None = None,
        volume_goal_context: str = "",
    ) -> list[dict[str, str]]:
        extra = instruction.strip() if instruction and instruction.strip() else "请生成节奏紧凑、每章有推进和章末钩子的章节规划。"
        goal_block = (
            f"\n{volume_goal_context.strip()}\n章节规划必须逐章服务以上卷目标，避免与已确认目标冲突。\n"
            if volume_goal_context.strip()
            else ""
        )

        system = get_prompt(
            "planning_chapter_plan_system", DEFAULT_CHAPTER_PLAN_SYSTEM_PROMPT
        )

        user = f"""项目：{project.title}
题材：{project.genre or '未指定'}
目标章节数：{chapter_count}

L1 总纲：
{l1_markdown}

L2 卷纲：
{l2_markdown}
{goal_block}
额外要求：
{extra}

输出结构：
{{
  "volume_title": "第一卷标题",
  "chapters": [
    {{
      "chapter_no": 1,
      "title": "章节标题",
      "goal": "本章目标",
      "conflict": "本章冲突",
      "summary": "本章主要事件摘要",
      "hook": "章末钩子"
    }}
  ]
}}"""
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def render_chapter_plan_markdown(data: dict[str, Any]) -> str:
        volume_title = data.get("volume_title") or "第一卷"
        chapters = data.get("chapters") if isinstance(data.get("chapters"), list) else []

        lines = [f"# {volume_title}章节规划", ""]
        for index, item in enumerate(chapters, start=1):
            chapter = item if isinstance(item, dict) else {}
            number = chapter.get("chapter_no") or index
            title = chapter.get("title") or "未命名"
            lines.append(f"## 第 {number} 章：{title}")
            lines.append("")
            lines.append(f"- 目标：{_text(chapter.get('goal'))}")
            lines.append(f"- 冲突：{_text(chapter.get('conflict'))}")
            lines.append(f"- 摘要：{_text(chapter.get('summary'))}")
            lines.append(f"- 章末钩子：{_text(chapter.get('hook'))}")
            lines.append("")

        return "\n".join(lines).strip() + "\n"
