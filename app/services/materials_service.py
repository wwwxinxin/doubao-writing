from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, desc, select

from app.models import Chapter, MaterialItem, Project, Volume, VolumeGoal
from app.services.draft_service import count_words

_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
MATERIAL_VARIABLES: list[dict[str, str]] = [
    {"key": "project_title", "label": "书名", "description": "项目书名"},
    {"key": "genre", "label": "题材", "description": "项目题材"},
    {"key": "sub_genre", "label": "子题材", "description": "项目子类型"},
    {"key": "logline", "label": "一句话简介", "description": "项目一句话故事"},
    {"key": "style_guide", "label": "文风指南", "description": "项目文风指南"},
    {"key": "chapter_no", "label": "章节序号", "description": "当前章节序号"},
    {"key": "chapter_title", "label": "章节标题", "description": "当前章节标题"},
    {"key": "chapter_summary", "label": "章节规划摘要", "description": "当前章节摘要"},
    {"key": "chapter_target_words", "label": "本章目标字数", "description": "章节目标字数"},
    {"key": "chapter_function", "label": "章节功能", "description": "蓝图章节功能类型（推进章/呼吸章等）"},
    {"key": "volume_title", "label": "所属卷名", "description": "当前章节所属分卷名称"},
    {"key": "volume_goal", "label": "卷目标", "description": "当前分卷关联的卷目标"},
    {"key": "today", "label": "今天日期", "description": "生成当天日期 YYYY-MM-DD"},
]
MATERIAL_VARIABLE_KEYS = {item["key"] for item in MATERIAL_VARIABLES}

MATERIAL_KIND_LABELS = {"template": "风格模板", "sample": "个人范文"}
MATERIAL_STAGE_ORDER = ["inspiration", "draft", "polish", "general", "sample"]
MATERIAL_STAGES: list[dict[str, str]] = [
    {
        "key": "inspiration",
        "label": "灵感风格模板",
        "kind": "template",
        "description": "AI 概要审改时参考的叙事气质、设定表达和语言风格。",
    },
    {
        "key": "draft",
        "label": "正文风格模板",
        "kind": "template",
        "description": "AI 写正文时参考的句式、节奏、描写和对话风格。",
    },
    {
        "key": "polish",
        "label": "正文润色模板",
        "kind": "template",
        "description": "AI 修复与单独润色正文时参考的表达方式和修改尺度。",
    },
    {
        "key": "general",
        "label": "通用风格模板",
        "kind": "template",
        "description": "未单独选用灵感、正文或润色模板时作为通用风格备用。",
    },
    {
        "key": "sample",
        "label": "个人范文",
        "kind": "sample",
        "description": "作者认可的参考段落或样章，会与当前环节的风格模板一起注入。",
    },
]
MATERIAL_STAGE_LABELS = {item["key"]: item["label"] for item in MATERIAL_STAGES}
MATERIAL_STAGE_KEYS = set(MATERIAL_STAGE_LABELS)
MATERIAL_KIND_KEYS = set(MATERIAL_KIND_LABELS)
_TITLE_MAX = 160
_CONTENT_MAX = 30000
_NOTE_MAX = 1000
_TAGS_MAX = 300
_CONTEXT_HEADERS = {
    "inspiration": "灵感风格参考（作者已选用；只学习叙事气质、设定表达与语言风格，不要照搬设定或原句）",
    "draft": "创作素材参考（作者已选用；只学习句式、节奏、描写与对话风格，不要照搬情节、人物设定或原句）",
    "polish": "润色风格参考（作者已选用；只学习表达方式与修改尺度，保留原意与情节，不要照搬原句）",
    "general": "创作素材参考（作者已选用；只学习句式、节奏、描写与对话风格，不要照搬情节、人物设定或原句）",
}


class MaterialError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _strip_limit(value: str | None, limit: int) -> str:
    return (value or "").strip()[:limit]


def _clean(value: str, field: str, limit: int, *, required: bool = False) -> str:
    text = (value or "").strip()
    if required and not text:
        raise MaterialError(f"请填写{field}。", 400)
    if len(text) > limit:
        raise MaterialError(f"{field}不能超过 {limit} 个字符。", 400)
    return text


def extract_template_variables(text: str | None) -> list[str]:
    seen: list[str] = []
    for match in _TEMPLATE_VAR_RE.finditer(text or ""):
        key = match.group(1)
        if key not in seen:
            seen.append(key)
    return seen


def unsupported_template_variables(text: str | None) -> list[str]:
    return [key for key in extract_template_variables(text) if key not in MATERIAL_VARIABLE_KEYS]


def validate_template_variables(text: str | None) -> None:
    unknown = unsupported_template_variables(text)
    if unknown:
        allowed = "、".join(f"{{{{{key}}}}}" for key in sorted(MATERIAL_VARIABLE_KEYS))
        bad = "、".join(f"{{{{{key}}}}}" for key in unknown)
        raise MaterialError(
            f"模板包含不支持的变量：{bad}。可用变量：{allowed}。",
            400,
        )


def render_template_text(
    text: str | None, variables: dict[str, str] | None = None
) -> tuple[str, list[str]]:
    """替换 {{变量名}} 占位符；返回 (渲染文本, 实际使用变量列表)。"""
    used: list[str] = []

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in variables:
            return match.group(0)
        if key not in used:
            used.append(key)
        value = str(variables.get(key) or "").strip()
        return value

    return _TEMPLATE_VAR_RE.sub(replace, text or ""), used


def build_material_variables(
    session: Session,
    project_id: str,
    *,
    chapter: Chapter | None = None,
    chapter_id: str | None = None,
) -> dict[str, str]:
    """构造模板渲染变量：项目信息 + 可选章节/分卷/卷目标。"""
    project = session.get(Project, project_id)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    variables: dict[str, str] = {
        "project_title": getattr(project, "title", "") or "",
        "genre": getattr(project, "genre", "") or "",
        "sub_genre": getattr(project, "sub_genre", "") or "",
        "logline": getattr(project, "logline", "") or "",
        "style_guide": getattr(project, "style_guide", "") or "",
        "today": today,
    }
    if chapter is None and chapter_id:
        candidate = session.get(Chapter, chapter_id)
        if candidate is not None and candidate.project_id == project_id:
            chapter = candidate
    if chapter is not None:
        variables.update(
            {
                "chapter_no": str(chapter.chapter_no or ""),
                "chapter_title": chapter.title or "",
                "chapter_summary": chapter.summary or "",
                "chapter_target_words": str(
                    chapter.target_words
                    or getattr(project, "chapter_target_words", None)
                    or ""
                ),
                "chapter_function": "",
                "volume_title": "",
                "volume_goal": "",
            }
        )
        try:
            from app.services import rhythm_service

            function_type = rhythm_service.get_chapter_function_type(chapter)
            if function_type:
                variables["chapter_function"] = rhythm_service.label_for(function_type)
        except Exception:  # noqa: BLE001 - 变量缺失不应阻塞生成
            pass
        if chapter.volume_id:
            volume = session.get(Volume, chapter.volume_id)
            if volume is not None and volume.project_id == project_id:
                variables["volume_title"] = volume.title or ""
            goal = session.exec(
                select(VolumeGoal).where(
                    VolumeGoal.project_id == project_id,
                    VolumeGoal.volume_id == chapter.volume_id,
                )
            ).first()
            if goal is not None:
                goal_text = "；".join(
                    part
                    for part in (
                        (goal.title or "").strip(),
                        (goal.goal or "").strip(),
                        (goal.plot_direction or "").strip(),
                    )
                    if part
                )
                variables["volume_goal"] = goal_text
    return variables


def _normalize_kind_stage(
    kind: str,
    stage: str,
    *,
    kind_provided: bool = True,
    stage_provided: bool = True,
    current_kind: str | None = None,
    current_stage: str | None = None,
) -> tuple[str, str]:
    if kind not in MATERIAL_KIND_KEYS:
        raise MaterialError("素材类型只能是风格模板或个人范文。", 400)
    if stage not in MATERIAL_STAGE_KEYS:
        raise MaterialError("素材环节不在支持范围内。", 400)
    if kind == "sample":
        return "sample", "sample"
    if stage == "sample":
        if not stage_provided and current_kind == "sample" and kind_provided:
            stage = "draft"
        else:
            raise MaterialError("风格模板不能放在“个人范文”环节，请选择具体模板类型。", 400)
    return kind, stage


def _item_dict(item: MaterialItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "project_id": item.project_id,
        "kind": item.kind,
        "kind_label": MATERIAL_KIND_LABELS.get(item.kind, item.kind),
        "stage": item.stage,
        "stage_label": MATERIAL_STAGE_LABELS.get(item.stage, item.stage),
        "title": item.title,
        "content": item.content,
        "note": item.note or "",
        "tags": item.tags or "",
        "is_active": bool(item.is_active),
        "char_count": count_words(item.content),
        "variables_used": extract_template_variables(item.content),
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def _sort_items(items: list[MaterialItem]) -> list[MaterialItem]:
    order = {key: index for index, key in enumerate(MATERIAL_STAGE_ORDER)}
    return sorted(
        items,
        key=lambda item: (
            0 if item.is_active else 1,
            order.get(item.stage, 99),
            -item.updated_at.timestamp() if item.updated_at else 0,
            item.title,
        ),
    )


def list_items(session: Session, project_id: str) -> list[MaterialItem]:
    rows = session.exec(
        select(MaterialItem).where(MaterialItem.project_id == project_id)
    ).all()
    return _sort_items(list(rows))


def get_item(session: Session, project_id: str, item_id: str) -> MaterialItem:
    item = session.get(MaterialItem, item_id)
    if item is None or item.project_id != project_id:
        raise MaterialError("素材不存在，可能已被删除。", 404)
    return item


def _deactivate_stage(
    session: Session,
    project_id: str,
    stage: str,
    *,
    exclude_id: str | None = None,
) -> None:
    rows = session.exec(
        select(MaterialItem).where(
            MaterialItem.project_id == project_id,
            MaterialItem.stage == stage,
            MaterialItem.is_active == True,  # noqa: E712
        )
    ).all()
    now = _utcnow()
    for row in rows:
        if row.id == exclude_id:
            continue
        row.is_active = False
        row.updated_at = now
        session.add(row)


def build_library(session: Session, project_id: str) -> dict[str, Any]:
    rows = list_items(session, project_id)
    by_stage = {key: 0 for key in MATERIAL_STAGE_ORDER}
    active_by_stage: dict[str, dict[str, Any]] = {}
    for row in rows:
        by_stage[row.stage] = by_stage.get(row.stage, 0) + 1
        if row.is_active and row.stage not in active_by_stage:
            active_by_stage[row.stage] = _item_dict(row)
    stats = {
        "total_count": len(rows),
        "template_count": sum(1 for row in rows if row.kind == "template"),
        "sample_count": sum(1 for row in rows if row.kind == "sample"),
        "active_count": sum(1 for row in rows if row.is_active),
        "total_chars": sum(count_words(row.content) for row in rows),
        "by_stage": by_stage,
        "active_by_stage": active_by_stage,
    }
    return {
        "project_id": project_id,
        "items": [_item_dict(row) for row in rows],
        "stats": stats,
        "stages": MATERIAL_STAGES,
        "variables": MATERIAL_VARIABLES,
    }


def create_item(session: Session, project_id: str, payload: Any) -> dict[str, Any]:
    kind = getattr(payload, "kind", "template") or "template"
    stage = getattr(payload, "stage", "draft") or "draft"
    kind, stage = _normalize_kind_stage(
        kind,
        stage,
        kind_provided=True,
        stage_provided=True,
    )
    title = _clean(getattr(payload, "title", ""), "标题", _TITLE_MAX, required=True)
    content = _clean(getattr(payload, "content", ""), "模板正文", _CONTENT_MAX, required=True)
    validate_template_variables(content)
    note = _clean(getattr(payload, "note", "") or "", "适用说明", _NOTE_MAX)
    validate_template_variables(note)
    tags = _clean(getattr(payload, "tags", "") or "", "标签", _TAGS_MAX)
    is_active = bool(getattr(payload, "is_active", False))
    now = _utcnow()
    item = MaterialItem(
        project_id=project_id,
        kind=kind,
        stage=stage,
        title=title,
        content=content,
        note=note,
        tags=tags,
        is_active=is_active,
        created_at=now,
        updated_at=now,
    )
    if is_active:
        _deactivate_stage(session, project_id, stage)
    session.add(item)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(item)
    return _item_dict(item)


def update_item(
    session: Session,
    project_id: str,
    item_id: str,
    payload: Any,
) -> dict[str, Any]:
    item = get_item(session, project_id, item_id)
    provided = set(getattr(payload, "model_fields_set", set()) or set())
    new_kind = getattr(payload, "kind", None) if "kind" in provided else item.kind
    if "kind" in provided and new_kind is None:
        raise MaterialError("素材类型不能为空。", 400)
    if "stage" in provided and getattr(payload, "stage", None) is None:
        raise MaterialError("素材环节不能为空。", 400)
    new_stage = getattr(payload, "stage", None) if "stage" in provided else item.stage
    new_kind, new_stage = _normalize_kind_stage(
        new_kind or item.kind,
        new_stage or item.stage,
        kind_provided="kind" in provided,
        stage_provided="stage" in provided,
        current_kind=item.kind,
        current_stage=item.stage,
    )
    if "title" in provided:
        if getattr(payload, "title", None) is None:
            raise MaterialError("请填写标题。", 400)
        item.title = _clean(getattr(payload, "title", ""), "标题", _TITLE_MAX, required=True)
    if "content" in provided:
        if getattr(payload, "content", None) is None:
            raise MaterialError("请填写模板正文。", 400)
        item.content = _clean(
            getattr(payload, "content", ""), "模板正文", _CONTENT_MAX, required=True
        )
        validate_template_variables(item.content)
    if "note" in provided:
        item.note = _clean(getattr(payload, "note", None) or "", "适用说明", _NOTE_MAX)
        validate_template_variables(item.note)
    if "tags" in provided:
        item.tags = _clean(getattr(payload, "tags", None) or "", "标签", _TAGS_MAX)
    if "is_active" in provided:
        if getattr(payload, "is_active", None) is None:
            raise MaterialError("选用状态不能为空。", 400)
        item.is_active = bool(getattr(payload, "is_active"))

    stage_changed = new_stage != item.stage
    item.kind = new_kind
    item.stage = new_stage
    if item.is_active and (stage_changed or "is_active" in provided):
        _deactivate_stage(session, project_id, item.stage, exclude_id=item.id)
    item.updated_at = _utcnow()
    session.add(item)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(item)
    return _item_dict(item)


def delete_item(session: Session, project_id: str, item_id: str) -> None:
    item = get_item(session, project_id, item_id)
    session.delete(item)
    session.commit()


def activate_item(session: Session, project_id: str, item_id: str) -> dict[str, Any]:
    item = get_item(session, project_id, item_id)
    _deactivate_stage(session, project_id, item.stage, exclude_id=item.id)
    item.is_active = True
    item.updated_at = _utcnow()
    session.add(item)
    session.commit()
    return build_library(session, project_id)


def deactivate_item(session: Session, project_id: str, item_id: str) -> dict[str, Any]:
    item = get_item(session, project_id, item_id)
    if item.is_active:
        item.is_active = False
        item.updated_at = _utcnow()
        session.add(item)
        session.commit()
    return build_library(session, project_id)


def get_active_item(session: Session, project_id: str, stage: str) -> MaterialItem | None:
    return session.exec(
        select(MaterialItem)
        .where(
            MaterialItem.project_id == project_id,
            MaterialItem.stage == stage,
            MaterialItem.is_active == True,  # noqa: E712
        )
        .order_by(desc(MaterialItem.updated_at))
    ).first()


def _truncate(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    marker = "……（已截断）"
    cut = max(40, limit - len(marker))
    return text[:cut].rstrip() + marker


def _render_block(
    item: MaterialItem,
    limit: int,
    variables: dict[str, str] | None = None,
) -> tuple[str, list[str]]:
    """渲染单条素材模板；未传入上下文变量时也执行项目级变量替换。"""
    variables = variables or {}
    used: list[str] = []
    title, title_used = render_template_text(item.title, variables)
    used.extend(key for key in title_used if key not in used)
    note, note_used = render_template_text(item.note or "", variables)
    used.extend(key for key in note_used if key not in used)
    content, content_used = render_template_text(item.content or "", variables)
    used.extend(key for key in content_used if key not in used)

    header = f"【{MATERIAL_STAGE_LABELS.get(item.stage, item.stage)}】{title}"
    lines = [header]
    if note.strip():
        lines.append(f"适用说明：{note.strip()}")
    lines.append("内容：")
    prefix_len = sum(len(line) + 1 for line in lines)
    body_budget = max(160, limit - prefix_len)
    lines.append(_truncate(content.strip(), body_budget))
    return "\n".join(lines), used


def _collect_context_items(
    session: Session,
    project_id: str,
    stage: str,
    *,
    include_sample: bool,
    explicit_item: MaterialItem | None = None,
) -> tuple[list[MaterialItem], list[str]]:
    items: list[MaterialItem] = []
    warnings: list[str] = []
    if explicit_item is not None:
        items.append(explicit_item)
    else:
        active = get_active_item(session, project_id, stage)
        if active is None and stage in {"inspiration", "draft", "polish"}:
            fallback = get_active_item(session, project_id, "general")
            if fallback is not None:
                active = fallback
                warnings.append("当前环节未单独选用模板，已使用通用风格模板。")
        if active is not None:
            items.append(active)
    if include_sample:
        sample = get_active_item(session, project_id, "sample")
        if sample is not None and all(item.id != sample.id for item in items):
            items.append(sample)
    return items, warnings


def build_stage_materials_context(
    session: Session,
    project_id: str,
    stage: str,
    *,
    include_sample: bool = True,
    max_chars: int = 1800,
    material_id: str | None = None,
    chapter: Chapter | None = None,
    chapter_id: str | None = None,
    variables: dict[str, str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """构造注入提示词的素材上下文，返回 (文本, 统计信息)。

    模板支持 {{project_title}}、{{chapter_title}} 等变量；未传 chapter 时也会自动
    注入项目级变量（书名、题材、简介、文风指南、当天日期）。
    """
    if stage not in MATERIAL_STAGE_LABELS or stage == "sample":
        return "", {"included": False, "chars": 0, "titles": [], "stages": [], "warnings": []}
    explicit: MaterialItem | None = None
    if material_id:
        explicit = get_item(session, project_id, material_id)
        if explicit.kind != "template" or explicit.stage not in {stage, "general"}:
            label = MATERIAL_STAGE_LABELS.get(stage, stage)
            raise MaterialError(f"所选素材不是可用于“{label}”的风格模板，请重新选择。", 400)
    items, warnings = _collect_context_items(
        session,
        project_id,
        stage,
        include_sample=include_sample,
        explicit_item=explicit,
    )
    if not items:
        return "", {
            "included": False,
            "chars": 0,
            "titles": [],
            "stages": [],
            "warnings": warnings,
        }
    render_variables = (
        dict(variables)
        if variables is not None
        else build_material_variables(
            session, project_id, chapter=chapter, chapter_id=chapter_id
        )
    )
    header = _CONTEXT_HEADERS.get(stage, _CONTEXT_HEADERS["draft"])
    available = max(300, max_chars - len(header) - 8)
    per_item = max(180, available // len(items))
    blocks: list[str] = []
    variables_used: list[str] = []
    for item in items:
        block, used = _render_block(item, per_item, render_variables)
        blocks.append(block)
        variables_used.extend(key for key in used if key not in variables_used)
    section = header + "\n\n" + "\n\n".join(blocks)
    return section, {
        "included": True,
        "chars": len(section),
        "titles": [item.title for item in items],
        "stages": [item.stage for item in items],
        "warnings": warnings,
        "variables_used": variables_used,
    }


def preview_template(
    session: Session,
    project_id: str,
    *,
    content: str,
    title: str = "",
    note: str = "",
    stage: str = "draft",
    chapter_id: str | None = None,
) -> dict[str, Any]:
    """预览素材模板变量替换效果，不要求先保存。"""
    chapter = None
    if chapter_id:
        chapter = session.get(Chapter, chapter_id)
        if chapter is not None and chapter.project_id != project_id:
            raise MaterialError("章节不属于当前项目。", 400)
    variables = build_material_variables(
        session, project_id, chapter=chapter, chapter_id=chapter_id
    )
    rendered_title, used_title = render_template_text(title, variables)
    rendered_note, used_note = render_template_text(note, variables)
    rendered_content, used_content = render_template_text(content, variables)
    used: list[str] = []
    for key in [*used_title, *used_note, *used_content]:
        if key not in used:
            used.append(key)
    return {
        "rendered_title": rendered_title,
        "rendered_note": rendered_note,
        "rendered_content": rendered_content,
        "variables_used": used,
        "unknown_variables": unsupported_template_variables(
            f"{title}\n{note}\n{content}"
        ),
        "stage_label": MATERIAL_STAGE_LABELS.get(stage, stage),
        "chapter": (
            {
                "id": chapter.id,
                "chapter_no": chapter.chapter_no,
                "title": chapter.title or "未命名",
            }
            if chapter is not None
            else None
        ),
        "variables": MATERIAL_VARIABLES,
    }


def build_draft_materials_context(
    session: Session,
    project_id: str,
    *,
    max_chars: int = 1800,
    chapter: Chapter | None = None,
    chapter_id: str | None = None,
) -> tuple[str, dict[str, Any]]:
    return build_stage_materials_context(
        session,
        project_id,
        "draft",
        include_sample=True,
        max_chars=max_chars,
        chapter=chapter,
        chapter_id=chapter_id,
    )


def build_repair_materials_context(
    session: Session,
    project_id: str,
    *,
    max_chars: int = 1800,
    chapter: Chapter | None = None,
    chapter_id: str | None = None,
) -> tuple[str, dict[str, Any]]:
    return build_stage_materials_context(
        session,
        project_id,
        "polish",
        include_sample=True,
        max_chars=max_chars,
        chapter=chapter,
        chapter_id=chapter_id,
    )


def build_inspiration_materials_context(
    session: Session,
    project_id: str,
    *,
    max_chars: int = 1400,
) -> tuple[str, dict[str, Any]]:
    return build_stage_materials_context(
        session,
        project_id,
        "inspiration",
        include_sample=False,
        max_chars=max_chars,
    )


def build_polish_materials_context(
    session: Session,
    project_id: str,
    *,
    material_id: str | None = None,
    max_chars: int = 1800,
    chapter: Chapter | None = None,
    chapter_id: str | None = None,
) -> tuple[str, dict[str, Any]]:
    return build_stage_materials_context(
        session,
        project_id,
        "polish",
        include_sample=True,
        max_chars=max_chars,
        material_id=material_id,
        chapter=chapter,
        chapter_id=chapter_id,
    )


def build_overview_summary(session: Session, project_id: str) -> dict[str, Any]:
    rows = list_items(session, project_id)
    active_rows = [row for row in rows if row.is_active]
    return {
        "total_count": len(rows),
        "template_count": sum(1 for row in rows if row.kind == "template"),
        "sample_count": sum(1 for row in rows if row.kind == "sample"),
        "active_count": len(active_rows),
        "active_titles": [row.title for row in active_rows],
        "active_stage_labels": [
            MATERIAL_STAGE_LABELS.get(row.stage, row.stage) for row in active_rows
        ],
        "has_materials": bool(rows),
        "has_active": bool(active_rows),
    }