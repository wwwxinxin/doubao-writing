from __future__ import annotations

from typing import Any

from app.models import Chapter, Project

BLUEPRINT_PROMPT_VERSION = "blueprint_v2"


def _value(value: Any, default: str = "待补充") -> str:
    if value is None or value == "":
        return default
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
        return "\n".join(f"- {item}" for item in items) if items else default
    if isinstance(value, dict):
        lines = [f"- {key}：{item}" for key, item in value.items() if item]
        return "\n".join(lines) if lines else default
    return str(value)


class BlueprintAgent:
    name = "blueprint_agent"
    prompt_version = BLUEPRINT_PROMPT_VERSION

    @staticmethod
    def build_messages(
        project: Project,
        chapter: Chapter,
        l1_markdown: str,
        l2_markdown: str,
        setting_context: str = "",
    ) -> list[dict[str, str]]:
        system = """你是长篇小说单章施工蓝图架构师。
请根据已批准的 L1、L2、章节规划和当前章节信息，生成可直接交给正文模型执行的章节蓝图。
只输出 JSON，不要输出 Markdown 代码块或解释。
蓝图必须约束本章目标、场景、冲突、人物变化、伏笔操作、章末钩子和禁止偏离项；不要直接写完整正文。"""

        setting_block = (
            f"设定资料库（必须遵守，不得改写人物状态、关系与世界观规则）：\n{setting_context}\n\n"
            if setting_context.strip()
            else ""
        )
        user = f"""项目：{project.title}
题材：{project.genre or '未指定'}
风格：{project.style_guide or '未指定'}

{setting_block}L1 总纲：
{l1_markdown}

L2 卷纲：
{l2_markdown}

当前章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》
章节规划摘要：
{chapter.summary or '暂无详细规划，请依据 L1/L2 合理设计。'}

输出 JSON 结构：
{{
  "chapter_no": {chapter.chapter_no},
  "title": "章节标题",
  "summary": "本章剧情摘要",
  "pov": "叙事视角",
  "target_word_count": [2500, 3500],
  "scenes": [
    {{
      "scene_no": 1,
      "location": "场景地点",
      "goal": "场景目标",
      "conflict": "场景冲突",
      "must_happen": ["必须发生的事件"],
      "forbidden": ["禁止发生的偏离"]
    }}
  ],
  "character_arcs": [
    {{
      "name": "人物名",
      "emotion_start": "开场情绪",
      "emotion_end": "结束情绪",
      "decision": "本章做出的决定"
    }}
  ],
  "foreshadow_ops": [
    {{"operation": "plant/advance/recover", "content": "伏笔内容"}}
  ],
  "expected_state_changes": [
    {{"type": "relation/location/item/goal/power", "content": "预期状态变化"}}
  ],
  "chapter_end_hook": "章末钩子",
  "forbidden": ["全章禁止事项"]
}}"""

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def render_markdown(data: dict[str, Any]) -> str:
        scenes = data.get("scenes") if isinstance(data.get("scenes"), list) else []
        characters = data.get("character_arcs") if isinstance(data.get("character_arcs"), list) else []
        foreshadows = data.get("foreshadow_ops") if isinstance(data.get("foreshadow_ops"), list) else []
        changes = data.get("expected_state_changes") if isinstance(data.get("expected_state_changes"), list) else []

        lines = [
            f"# 第 {data.get('chapter_no') or '?'} 章：{data.get('title') or '未命名'}",
            "",
            "## 本章摘要",
            _value(data.get("summary")),
            "",
            "## 视角与字数",
            f"- 视角：{_value(data.get('pov'))}",
            f"- 目标字数：{_value(data.get('target_word_count'))}",
            "",
            "## 场景施工",
        ]

        if scenes:
            for index, scene in enumerate(scenes, start=1):
                item = scene if isinstance(scene, dict) else {}
                lines.extend(
                    [
                        f"### 场景 {item.get('scene_no') or index}：{_value(item.get('location'), '未指定地点')}",
                        f"- 目标：{_value(item.get('goal'))}",
                        f"- 冲突：{_value(item.get('conflict'))}",
                        f"- 必须发生：{_value(item.get('must_happen'))}",
                        f"- 禁止偏离：{_value(item.get('forbidden'))}",
                        "",
                    ]
                )
        else:
            lines.extend([_value(None), ""])

        lines.extend(["## 人物变化"])
        if characters:
            for character in characters:
                item = character if isinstance(character, dict) else {}
                lines.append(
                    f"- {_value(item.get('name'), '未命名人物')}："
                    f"{_value(item.get('emotion_start'))} → {_value(item.get('emotion_end'))}；"
                    f"决定：{_value(item.get('decision'))}"
                )
        else:
            lines.append("- 待补充")

        lines.extend(["", "## 伏笔操作"])
        lines.append(_value(foreshadows))

        lines.extend(["", "## 预期状态变化"])
        lines.append(_value(changes))

        lines.extend(
            [
                "",
                "## 章末钩子",
                _value(data.get("chapter_end_hook")),
                "",
                "## 全章禁止事项",
                _value(data.get("forbidden")),
                "",
            ]
        )

        return "\n".join(lines)
