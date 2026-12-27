from __future__ import annotations

import json
from typing import Any

from sqlmodel import Session, select

from app.models import Chapter

FUNCTION_TYPE_LABELS: dict[str, str] = {
    "advance": "推进章",
    "breath": "呼吸章",
    "turn": "转折章",
    "climax": "高潮章",
    "transition": "过渡章",
    "setup": "布局章",
}
FUNCTION_TYPE_DESCRIPTIONS: dict[str, str] = {
    "advance": "推进主线冲突、目标或关键行动，让局势明显向前。",
    "breath": "缓冲、日常、关系铺垫或情绪回落，让读者喘口气。",
    "turn": "信息反转、立场变化或局势翻盘，改变读者预期。",
    "climax": "集中爆发冲突、兑现期待或完成阶段高潮。",
    "transition": "场景、时间、视角切换，或为下一阶段做铺垫。",
    "setup": "埋设规则、伏笔、人物登场或世界观信息。",
}
FUNCTION_TYPE_ALIASES: dict[str, str] = {
    "advance": "advance",
    "推进": "advance",
    "推进章": "advance",
    "plot": "advance",
    "breath": "breath",
    "呼吸": "breath",
    "呼吸章": "breath",
    "breather": "breath",
    "turn": "turn",
    "转折": "turn",
    "转折章": "turn",
    "twist": "turn",
    "climax": "climax",
    "高潮": "climax",
    "高潮章": "climax",
    "transition": "transition",
    "过渡": "transition",
    "过渡章": "transition",
    "setup": "setup",
    "布局": "setup",
    "布局章": "setup",
    "铺垫": "setup",
}
UNCLASSIFIED_LABEL = "未标注"
CONSECUTIVE_ADVANCE_LIMIT = 3
CONSECUTIVE_BREATH_LIMIT = 2


def normalize_function_type(value: Any) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    if raw in FUNCTION_TYPE_ALIASES:
        return FUNCTION_TYPE_ALIASES[raw]
    # 兼容模型输出“advance（推进章）”或“推进章 / advance”等带说明的格式
    for token in raw.replace("（", " ").replace("）", " ").replace("/", " ").replace("(", " ").replace(")", " ").split():
        cleaned = token.strip("：:，,。.;；")
        if cleaned in FUNCTION_TYPE_ALIASES:
            return FUNCTION_TYPE_ALIASES[cleaned]
    return ""


def label_for(function_type: str) -> str:
    return FUNCTION_TYPE_LABELS.get(function_type) or UNCLASSIFIED_LABEL


def get_chapter_function_type(chapter: Chapter) -> str:
    raw = chapter.blueprint_json or ""
    if not raw:
        return ""
    try:
        blueprint = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return ""
    if not isinstance(blueprint, dict):
        return ""
    for key in ("function_type", "chapter_function", "function", "chapter_type"):
        normalized = normalize_function_type(blueprint.get(key))
        if normalized:
            return normalized
    return ""


def build_rhythm_stats(
    session: Session,
    project_id: str,
    chapters: list[Chapter] | None = None,
) -> dict[str, Any]:
    """统计全书章节功能类型，并提醒连续推进/连续呼吸等机械节奏。"""
    if chapters is None:
        chapters = list(
            session.exec(
                select(Chapter)
                .where(Chapter.project_id == project_id)
                .order_by(Chapter.chapter_no.asc())
            ).all()
        )
    else:
        chapters = sorted(chapters, key=lambda item: (item.chapter_no or 0, item.id))

    counts: dict[str, int] = {key: 0 for key in FUNCTION_TYPE_LABELS}
    counts["unclassified"] = 0
    items: list[dict[str, Any]] = []
    for chapter in chapters:
        function_type = get_chapter_function_type(chapter)
        counts[function_type or "unclassified"] += 1
        items.append(
            {
                "chapter_id": chapter.id,
                "chapter_no": chapter.chapter_no,
                "title": chapter.title or "未命名",
                "function_type": function_type,
                "function_label": label_for(function_type),
                "blueprint_status": chapter.blueprint_status,
            }
        )

    warnings: list[dict[str, Any]] = []

    def evaluate_run(run_type: str, run: list[dict[str, Any]]) -> None:
        length = len(run)
        if run_type == "advance" and length >= CONSECUTIVE_ADVANCE_LIMIT:
            start, end = run[0], run[-1]
            warnings.append(
                {
                    "id": f"rhythm_advance_{start['chapter_no']}_{end['chapter_no']}",
                    "code": "consecutive_advance",
                    "severity": "warning",
                    "function_type": "advance",
                    "function_label": "推进章",
                    "length": length,
                    "start_chapter_no": start["chapter_no"],
                    "end_chapter_no": end["chapter_no"],
                    "chapter_ids": [item["chapter_id"] for item in run],
                    "message": (
                        f"第 {start['chapter_no']}–{end['chapter_no']} 章连续 {length} 章都是推进章，"
                        "持续高压推进容易让读者疲劳，建议插入呼吸章、过渡章或转折章调节节奏。"
                    ),
                    "suggestion": "把其中一章改成呼吸章（日常/关系/情绪回落）或转折章（反转预期），保留最关键的一次推进。",
                }
            )
        elif run_type == "breath" and length >= CONSECUTIVE_BREATH_LIMIT:
            start, end = run[0], run[-1]
            warnings.append(
                {
                    "id": f"rhythm_breath_{start['chapter_no']}_{end['chapter_no']}",
                    "code": "consecutive_breath",
                    "severity": "warning",
                    "function_type": "breath",
                    "function_label": "呼吸章",
                    "length": length,
                    "start_chapter_no": start["chapter_no"],
                    "end_chapter_no": end["chapter_no"],
                    "chapter_ids": [item["chapter_id"] for item in run],
                    "message": (
                        f"第 {start['chapter_no']}–{end['chapter_no']} 章连续 {length} 章都是呼吸章，"
                        "主线可能停滞，建议插入推进章、转折章或布局章重新拉起冲突。"
                    ),
                    "suggestion": "合并或压缩其中一章的日常内容，把另一章改为推进章，明确主角目标或核心冲突的变化。",
                }
            )

    current_type = ""
    current_run: list[dict[str, Any]] = []
    for item in items:
        run_type = item["function_type"]
        if run_type and run_type == current_type:
            current_run.append(item)
            continue
        if current_run and current_type:
            evaluate_run(current_type, current_run)
        if run_type:
            current_type = run_type
            current_run = [item]
        else:
            current_type = ""
            current_run = []
    if current_run and current_type:
        evaluate_run(current_type, current_run)

    classified = sum(counts[key] for key in FUNCTION_TYPE_LABELS)
    total = len(items)
    stats = {
        "total": total,
        "classified": classified,
        "unclassified": counts["unclassified"],
        "classified_ratio": round(classified / total, 3) if total else 0.0,
        "warning_count": len(warnings),
        "counts": counts,
        "limits": {
            "advance": CONSECUTIVE_ADVANCE_LIMIT,
            "breath": CONSECUTIVE_BREATH_LIMIT,
        },
    }
    return {
        "types": [
            {
                "value": key,
                "label": FUNCTION_TYPE_LABELS[key],
                "description": FUNCTION_TYPE_DESCRIPTIONS.get(key, ""),
            }
            for key in FUNCTION_TYPE_LABELS
        ],
        "items": items,
        "counts": counts,
        "stats": stats,
        "warnings": warnings,
        "sequence_issues": warnings,
    }