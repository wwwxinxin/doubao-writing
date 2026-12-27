from __future__ import annotations

import json
import re
from typing import Any

from app.models import Project
from app.services.prompt_registry_service import get_prompt

PREMISE_REVIEW_PROMPT_VERSION = "inspiration_premise_v1"
VOLUME_PLAN_PROMPT_VERSION = "inspiration_volume_v1"
PREMISE_REVIEW_AGENT_NAME = "inspiration_premise_agent"
VOLUME_PLAN_AGENT_NAME = "inspiration_volume_agent"

DEFAULT_PREMISE_REVIEW_SYSTEM_PROMPT = """你是资深长篇小说策划编辑，擅长把作者的故事概要审改得更清楚、更有推进力。
请遵守：
1. 先肯定值得保留的核心创意，再指出问题，不要为了显得专业而推翻作者方向；
2. 修改稿必须保留原概要的主要人物、核心冲突和题材气质，除非作者在修改要求里明确要求改变；
3. 修改稿是一份完整、可直接替换原总概要的中文故事概要，不要写成大纲清单或创作说明；
4. 只输出 JSON，不要输出 Markdown 代码块、前后解释或多余文字。

输出 JSON 结构：
{
  "overall": "总体判断，2-3 句",
  "strengths": ["值得保留的亮点，2-4 条"],
  "weaknesses": ["需要补强的问题，2-4 条"],
  "suggestions": ["具体可执行的修改建议，2-5 条"],
  "revised_premise": "修改后的完整故事概要"
}"""

DEFAULT_VOLUME_PLAN_SYSTEM_PROMPT = """你是长篇小说分卷策划编辑，负责把全书构思拆解为可执行的各卷目标与推进安排。
请遵守：
1. 每卷都要有明确的本卷目标、主要情节方向、推进安排和卷末钩子；
2. 各卷之间要形成因果递进和冲突升级，不能只是把同一个冲突重复三遍；
3. 尊重作者给出的题材、人物、核心冲突与期望方向，不擅自更换主角或改变结局基调；
4. 只输出 JSON，不要输出 Markdown 代码块或解释；volumes 数组必须恰好包含指定卷数。

输出 JSON 结构：
{
  "volumes": [
    {
      "title": "本卷名称",
      "goal": "本卷主角要达成的核心目标",
      "plot_direction": "本卷主要情节方向和关键事件",
      "progression": "本卷节奏与推进安排，可按前中后段说明",
      "ending_hook": "卷末钩子或下一卷引线"
    }
  ]
}"""


class InspirationAgentError(ValueError):
    """模型返回内容无法解析为预期结构。"""


def _text(value: Any, default: str = "待补充") -> str:
    if value is None or value == "":
        return default
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
        return "\n".join(f"- {item}" for item in items) if items else default
    return str(value).strip() or default


def _str_list(value: Any, limit: int = 8) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text:
            result.append(text[:800])
        if len(result) >= limit:
            break
    return result


class InspirationAgent:
    """灵感策划：总概要审改与卷目标推演。只产出提案，不直接覆盖作者内容。"""

    @staticmethod
    def build_premise_review_messages(
        project: Project,
        profile_premise: str,
        protagonist: str,
        core_conflict: str,
        desired_direction: str,
        instruction: str | None,
        reference_context: str = "",
    ) -> list[dict[str, str]]:
        system = get_prompt(
            "inspiration_premise_system", DEFAULT_PREMISE_REVIEW_SYSTEM_PROMPT
        )

        instruction_text = (instruction or "").strip() or "请审改总概要：保留核心创意，补强主线冲突、人物目标和推进动力。"
        reference_block = (
            f"\n可参考的项目资料（仅供校对，不要照抄成概要）：\n{reference_context}\n"
            if reference_context.strip()
            else ""
        )
        user = f"""项目：{project.title}
题材：{project.genre or '未指定'} / {project.sub_genre or '未指定'}
一句话故事：{project.logline or '未填写'}
风格：{project.style_guide or '未指定'}

作者当前总概要：
{profile_premise.strip()}

主角与目标：
{protagonist.strip() or '未填写'}

核心冲突：
{core_conflict.strip() or '未填写'}

想写的方向 / 期望结局：
{desired_direction.strip() or '未填写'}

本次修改要求：
{instruction_text}
{reference_block}
请按 JSON 结构输出审改结果。"""
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def render_premise_review(data: dict[str, Any]) -> str:
        overall = str(data.get("overall") or "").strip() or "模型未给出总体判断。"
        strengths = _str_list(data.get("strengths"))
        weaknesses = _str_list(data.get("weaknesses"))
        suggestions = _str_list(data.get("suggestions"))

        lines = ["## 总体判断", overall, ""]
        lines.extend(["## 可以保留", _text(strengths, "- 暂未提炼出明确亮点")])
        lines.append("")
        lines.extend(["## 需要补强", _text(weaknesses, "- 暂未指出明确问题")])
        lines.append("")
        lines.extend(["## 修改建议", _text(suggestions, "- 暂未给出具体建议")])
        return "\n".join(lines).strip()

    @staticmethod
    def build_volume_plan_messages(
        project: Project,
        profile_premise: str,
        protagonist: str,
        core_conflict: str,
        desired_direction: str,
        reference_context: str,
        volume_count: int,
        instruction: str | None,
    ) -> list[dict[str, str]]:
        system = get_prompt(
            "inspiration_volume_system", DEFAULT_VOLUME_PLAN_SYSTEM_PROMPT
        )

        instruction_text = (
            (instruction or "").strip()
            or f"请结合总概要与资料，推演全书 {volume_count} 卷的目标与推进安排。"
        )
        reference_block = (
            f"\n可参考资料（含设定、L1 总纲和已有分卷，供你保持连贯）：\n{reference_context}\n"
            if reference_context.strip()
            else ""
        )
        user = f"""项目：{project.title}
题材：{project.genre or '未指定'} / {project.sub_genre or '未指定'}
一句话故事：{project.logline or '未填写'}
风格：{project.style_guide or '未指定'}

作者总概要：
{profile_premise.strip()}

主角与目标：
{protagonist.strip() or '未填写'}

核心冲突：
{core_conflict.strip() or '未填写'}

想写的方向 / 期望结局：
{desired_direction.strip() or '未填写'}

目标卷数：{volume_count}
本次推演要求：{instruction_text}
{reference_block}
请按 JSON 结构输出恰好 {volume_count} 卷的卷目标提案。"""
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def parse_json(content: str) -> dict[str, Any]:
        raw = (content or "").strip()
        if not raw:
            raise InspirationAgentError("模型返回为空。")
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json|JSON)?\s*", "", raw)
            raw = re.sub(r"\s*```\s*$", "", raw)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            start = raw.find("{")
            end = raw.rfind("}")
            if start < 0 or end <= start:
                raise InspirationAgentError("模型返回不是有效 JSON。") from None
            try:
                data = json.loads(raw[start : end + 1])
            except json.JSONDecodeError as exc:
                raise InspirationAgentError("模型返回 JSON 无法解析。") from exc
        if not isinstance(data, dict):
            raise InspirationAgentError("模型返回 JSON 顶层必须是对象。")
        return data

    @staticmethod
    def normalize_review_result(
        data: dict[str, Any], fallback_premise: str
    ) -> dict[str, Any]:
        revised = str(data.get("revised_premise") or "").strip()
        if not revised:
            raise InspirationAgentError("审改结果缺少修改后的故事概要（revised_premise）。")
        if len(revised) > 20000:
            revised = revised[:20000]
        return {
            "overall": str(data.get("overall") or "").strip(),
            "strengths": _str_list(data.get("strengths")),
            "weaknesses": _str_list(data.get("weaknesses")),
            "suggestions": _str_list(data.get("suggestions")),
            "revised_premise": revised or fallback_premise,
        }

    @staticmethod
    def normalize_volume_items(data: dict[str, Any]) -> list[dict[str, str]]:
        raw_items = data.get("volumes")
        if not isinstance(raw_items, list) or not raw_items:
            raise InspirationAgentError("模型返回缺少 volumes 卷目标列表。")
        items: list[dict[str, str]] = []
        for index, raw in enumerate(raw_items[:8], start=1):
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or "").strip() or f"第 {index} 卷"
            items.append(
                {
                    "title": title[:200],
                    "goal": str(raw.get("goal") or "").strip()[:4000],
                    "plot_direction": str(raw.get("plot_direction") or "").strip()[:6000],
                    "progression": str(raw.get("progression") or "").strip()[:6000],
                    "ending_hook": str(raw.get("ending_hook") or "").strip()[:4000],
                }
            )
        if not items:
            raise InspirationAgentError("模型返回的卷目标列表为空。")
        return items