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

DEFAULT_REVIEW_CONFIG: dict[str, Any] = {
    "focus_categories": [],
    "ignored_categories": [],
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


def normalize_review_config(data: dict[str, Any] | None) -> dict[str, Any]:
    data = data if isinstance(data, dict) else {}
    focus = _dedupe_valid(data.get("focus_categories"))
    ignored = _dedupe_valid(data.get("ignored_categories"))

    # 同一维度同时出现在“优先”和“忽略”时，优先检查，避免指令自相矛盾。
    ignored = [category for category in ignored if category not in focus]
    extra = str(data.get("extra_instruction") or "").strip()[:2000]

    return {
        "focus_categories": focus,
        "ignored_categories": ignored,
        "extra_instruction": extra,
    }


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


def render_review_instructions(config: dict[str, Any]) -> str:
    config = normalize_review_config(config)
    lines: list[str] = []

    if config["focus_categories"]:
        lines.append(f"- 本项目优先检查：{_category_names(config['focus_categories'])}。")
    if config["ignored_categories"]:
        lines.append(
            f"- 本轮忽略以下维度，不要输出这些类别的问题：{_category_names(config['ignored_categories'])}。"
        )
    if config["extra_instruction"]:
        lines.append(f"- 作者额外要求：{config['extra_instruction']}")

    if not lines:
        return ""
    return "项目审稿偏好：\n" + "\n".join(lines)


def render_fix_instructions(config: dict[str, Any]) -> str:
    extra = str(config.get("extra_instruction") or "").strip()
    if not extra:
        return ""
    return f"修复时还需遵守作者要求：{extra}"
