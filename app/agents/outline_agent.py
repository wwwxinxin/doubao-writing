from __future__ import annotations

import json
import re
from typing import Any

from app.models import Project
from app.services.prompt_registry_service import get_prompt

PROMPT_VERSION = "l1_v1"

DEFAULT_L1_SYSTEM_PROMPT = """你是资深长篇小说主编和故事架构师。
你的任务是为商业网文生成 L1 全局设定与故事锚点。
必须遵守：
1. 只输出 JSON，不要输出 Markdown 代码块、解释或前后缀文字。
2. JSON 必须包含 title、logline、theme、selling_points、core_conflicts、protagonist、antagonist、world_setting、volume_direction、opening_hook 字段。
3. 内容要具体、可执行，避免空泛形容词；冲突必须能支撑长篇连载。
4. 不输出违法、低俗或明显侵权的内容。"""


class OutlineParseError(ValueError):
    pass


class OutlineAgent:
    name = "outline_agent"
    prompt_version = PROMPT_VERSION

    @staticmethod
    def build_l1_messages(project: Project, instruction: str | None = None) -> list[dict[str, str]]:
        user_instruction = instruction.strip() if instruction and instruction.strip() else "请基于现有信息生成完整的 L1 全局故事锚点。"

        system = get_prompt("outline_l1_system", DEFAULT_L1_SYSTEM_PROMPT)

        user = f"""书名：{project.title}
题材：{project.genre or '未指定'}
子题材：{project.sub_genre or '未指定'}
一句话故事：{project.logline or '未填写'}
风格要求：{project.style_guide or '未填写'}
目标字数：{project.target_words or '未指定'}

用户额外要求：
{user_instruction}

请输出符合以下结构的 JSON：
{{
  "title": "书名",
  "logline": "一句话故事",
  "theme": "核心主题",
  "selling_points": ["卖点1", "卖点2"],
  "core_conflicts": ["核心冲突1", "核心冲突2"],
  "protagonist": {{
    "name": "主角名",
    "goal": "长期目标",
    "weakness": "性格或能力短板",
    "arc": "成长弧线"
  }},
  "antagonist": {{
    "name": "主要对抗力量",
    "goal": "对方目标",
    "pressure": "对主角的持续压力"
  }},
  "world_setting": "世界观核心规则",
  "volume_direction": "第一卷方向和卷末高潮",
  "opening_hook": "开篇钩子"
}}"""

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def parse_json(content: str) -> dict[str, Any]:
        text = (content or "").strip()
        if not text:
            raise OutlineParseError("模型返回为空")

        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text).strip()

        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]

        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise OutlineParseError(f"大纲 JSON 解析失败：{exc}") from exc

        if not isinstance(data, dict):
            raise OutlineParseError("大纲结果不是 JSON 对象")
        return data

    @staticmethod
    def render_markdown(data: dict[str, Any]) -> str:
        def lines(value: Any) -> str:
            if isinstance(value, list):
                items = [str(item).strip() for item in value if str(item).strip()]
                return "\n".join(f"- {item}" for item in items) if items else "- 待补充"
            if value is None or str(value).strip() == "":
                return "待补充"
            return str(value).strip()

        def obj(value: Any) -> dict[str, Any]:
            return value if isinstance(value, dict) else {}

        protagonist = obj(data.get("protagonist"))
        antagonist = obj(data.get("antagonist"))

        return f"""# {data.get('title') or '未命名作品'}

## 一句话故事
{lines(data.get('logline'))}

## 核心主题
{lines(data.get('theme'))}

## 商业卖点
{lines(data.get('selling_points'))}

## 核心冲突
{lines(data.get('core_conflicts'))}

## 主角
- 姓名：{protagonist.get('name') or '待补充'}
- 长期目标：{protagonist.get('goal') or '待补充'}
- 短板：{protagonist.get('weakness') or '待补充'}
- 成长弧线：{protagonist.get('arc') or '待补充'}

## 主要对抗力量
- 名称：{antagonist.get('name') or '待补充'}
- 目标：{antagonist.get('goal') or '待补充'}
- 持续压力：{antagonist.get('pressure') or '待补充'}

## 世界观核心规则
{lines(data.get('world_setting'))}

## 第一卷方向
{lines(data.get('volume_direction'))}

## 开篇钩子
{lines(data.get('opening_hook'))}
"""
