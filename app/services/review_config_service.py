from __future__ import annotations

import json
from typing import Any

from sqlmodel import Session

from app.models import Project

REVIEW_CATEGORIES: dict[str, str] = {
    "blueprint": "蓝图执行",
    "continuity": "连续性/事实",
    "character": "人物动机",
    "pacing": "节奏结构",
    "foreshadow": "伏笔回收",
    "dialogue": "对话",
    "prose": "文笔表达",
    "other": "其他",
}

REVIEW_SEVERITY_LEVELS: dict[str, str] = {
    "blocker": "阻断",
    "major": "重要",
    "minor": "建议",
}

REVIEW_TEMPLATES: dict[str, dict[str, Any]] = {
    "balanced": {
        "id": "balanced",
        "name": "均衡通用",
        "description": "覆盖蓝图、连续性、人物、节奏、伏笔和文笔，适合大多数章节。",
        "focus_categories": [],
        "ignored_categories": [],
        "extra_instruction": "",
    },
    "web_serial": {
        "id": "web_serial",
        "name": "网文节奏与爽点",
        "description": "优先检查开篇钩子、冲突密度、主角目标反馈和章节推进。",
        "focus_categories": ["blueprint", "pacing", "character", "dialogue"],
        "ignored_categories": [],
        "extra_instruction": (
            "按商业网文标准检查：开篇是否快速进入冲突，本章目标、阻碍、行动和反馈是否清晰；"
            "是否存在大段设定说明、节奏拖沓、爽点不足或章末钩子弱的问题。"
        ),
    },
    "continuity_guard": {
        "id": "continuity_guard",
        "name": "连续性与伏笔守护",
        "description": "优先核对事实、时间线、人物状态、物品去向和伏笔推进回收。",
        "focus_categories": ["continuity", "foreshadow", "character"],
        "ignored_categories": [],
        "extra_instruction": (
            "严格核对已确认事实、人物关系、能力边界、时间地点、物品归属和章节时间线；"
            "检查新伏笔是否清晰，已有伏笔是否被遗忘、提前泄露或未按计划推进。"
        ),
    },
    "suspense": {
        "id": "suspense",
        "name": "悬疑推理",
        "description": "优先检查线索公平性、信息揭示节奏、动机和伏笔闭环。",
        "focus_categories": ["continuity", "foreshadow", "pacing", "character"],
        "ignored_categories": [],
        "extra_instruction": (
            "重点检查线索是否前后一致且对读者公平，推理链是否完整，信息揭示是否过早或过晚；"
            "反转必须有前置证据，避免靠巧合、角色降智或临时新增设定解决问题。"
        ),
    },
    "literary": {
        "id": "literary",
        "name": "人物情感与文笔",
        "description": "优先检查人物动机、情绪递进、对话质感和语言重复。",
        "focus_categories": ["character", "dialogue", "prose"],
        "ignored_categories": [],
        "extra_instruction": (
            "重点检查人物动机和情绪转折是否有足够铺垫，对话是否符合人物身份与潜台词；"
            "减少重复句式、空洞形容词和直白解释，让情绪更多通过动作、细节和对话呈现。"
        ),
    },
}

TEMPLATE_SEVERITY_OVERRIDES: dict[str, dict[str, str]] = {
    "web_serial": {"pacing": "major"},
    "continuity_guard": {
        "continuity": "blocker",
        "foreshadow": "major",
    },
    "suspense": {
        "continuity": "blocker",
        "foreshadow": "major",
    },
}

DEFAULT_REVIEW_CONFIG: dict[str, Any] = {
    "template_id": "balanced",
    "focus_categories": [],
    "ignored_categories": [],
    "severity_overrides": {},
    "extra_instruction": "",
}


def _dedupe_valid(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    result: list[str] = []
    for value in values:
        category = str(value or "").strip().lower()
        if category in REVIEW_CATEGORIES and category not in result:
            result.append(category)
    return result


def normalize_severity_overrides(values: Any) -> dict[str, str]:
    if not isinstance(values, dict):
        return {}

    result: dict[str, str] = {}
    for category in REVIEW_CATEGORIES:
        if category not in values:
            continue
        severity = str(values.get(category) or "").strip().lower()
        if severity in REVIEW_SEVERITY_LEVELS:
            result[category] = severity
    return result


def template_severity_overrides(template_id: str) -> dict[str, str]:
    return normalize_severity_overrides(
        TEMPLATE_SEVERITY_OVERRIDES.get(template_id, {})
    )


def normalize_review_config(data: dict[str, Any] | None) -> dict[str, Any]:
    data = data if isinstance(data, dict) else {}
    focus = _dedupe_valid(data.get("focus_categories"))
    ignored = _dedupe_valid(data.get("ignored_categories"))

    # 同一维度同时出现在“优先”和“忽略”时，优先检查，避免指令自相矛盾。
    ignored = [category for category in ignored if category not in focus]
    extra = str(data.get("extra_instruction") or "").strip()[:2000]

    requested_template_id = str(data.get("template_id") or "").strip()
    template = REVIEW_TEMPLATES.get(requested_template_id)
    base_fields_match_template = bool(
        template
        and focus == template["focus_categories"]
        and ignored == template["ignored_categories"]
        and extra == template["extra_instruction"]
    )

    # 兼容旧版本：旧配置没有 severity_overrides 字段时，若其他字段仍与模板一致，
    # 自动补入该模板的级别策略；前端显式传空对象则表示用户清空了覆盖项。
    if "severity_overrides" not in data and base_fields_match_template:
        overrides = template_severity_overrides(requested_template_id)
    else:
        overrides = normalize_severity_overrides(data.get("severity_overrides"))

    has_custom_values = bool(focus or ignored or extra or overrides)
    resolved_template_id = "custom" if has_custom_values else "balanced"

    if base_fields_match_template:
        template_overrides = template_severity_overrides(requested_template_id)
        if overrides == template_overrides:
            resolved_template_id = requested_template_id

    return {
        "template_id": resolved_template_id,
        "focus_categories": focus,
        "ignored_categories": ignored,
        "severity_overrides": overrides,
        "extra_instruction": extra,
    }


def list_templates() -> list[dict[str, Any]]:
    result = []
    for template_id, template in REVIEW_TEMPLATES.items():
        item = dict(template)
        item["severity_overrides"] = template_severity_overrides(template_id)
        result.append(item)
    return result


def get_project_settings(project: Project) -> dict[str, Any]:
    try:
        settings = json.loads(project.settings_json or "{}")
    except json.JSONDecodeError:
        return {}
    return settings if isinstance(settings, dict) else {}


def get_review_config(project: Project | None) -> dict[str, Any]:
    if project is None:
        return normalize_review_config(None)
    settings = get_project_settings(project)
    return normalize_review_config(settings.get("review_config"))


def update_project_review_config(
    session: Session,
    project: Project,
    data: dict[str, Any],
) -> dict[str, Any]:
    settings = get_project_settings(project)
    config = normalize_review_config(data)
    settings["review_config"] = config
    project.settings_json = json.dumps(settings, ensure_ascii=False)
    session.add(project)
    session.commit()
    session.refresh(project)
    return config


def _category_names(categories: list[str]) -> str:
    return "、".join(REVIEW_CATEGORIES.get(category, category) for category in categories)


def render_severity_overrides(config: dict[str, Any]) -> str:
    overrides = normalize_review_config(config)["severity_overrides"]
    if not overrides:
        return ""

    policies = [
        f"{REVIEW_CATEGORIES[category]}类问题按“{REVIEW_SEVERITY_LEVELS[severity]}”处理"
        for category, severity in overrides.items()
    ]
    return "- 严重级别裁定（覆盖模型自评级别）：" + "；".join(policies) + "。"


def render_review_instructions(config: dict[str, Any]) -> str:
    config = normalize_review_config(config)
    lines: list[str] = []

    if config["focus_categories"]:
        lines.append(f"- 本项目优先检查：{_category_names(config['focus_categories'])}。")
    if config["ignored_categories"]:
        lines.append(
            f"- 本轮忽略以下维度，不要输出这些类别的问题：{_category_names(config['ignored_categories'])}。"
        )
    severity_line = render_severity_overrides(config)
    if severity_line:
        lines.append(severity_line)
    if config["extra_instruction"]:
        lines.append(f"- 作者额外要求：{config['extra_instruction']}")

    if not lines:
        return ""
    return "项目审稿偏好：\n" + "\n".join(lines)


def render_fix_instructions(config: dict[str, Any]) -> str:
    config = normalize_review_config(config)
    lines = [
        "- 修复优先级以审稿报告中的最终 severity 为准：blocker 必须优先解决，major 按本轮修复范围处理，minor 可在不改变核心情节的前提下顺带改善。"
    ]
    if config["extra_instruction"]:
        lines.append(f"修复时还需遵守作者要求：{config['extra_instruction']}")
    return "\n".join(lines)
