from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, desc, select

from app.models import MaterialItem
from app.services.draft_service import count_words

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
    note = _clean(getattr(payload, "note", "") or "", "适用说明", _NOTE_MAX)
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
    if "note" in provided:
        item.note = _clean(getattr(payload, "note", None) or "", "适用说明", _NOTE_MAX)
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


def _render_block(item: MaterialItem, limit: int) -> str:
    header = f"【{MATERIAL_STAGE_LABELS.get(item.stage, item.stage)}】{item.title}"
    lines = [header]
    if (item.note or "").strip():
        lines.append(f"适用说明：{item.note.strip()}")
    lines.append("内容：")
    prefix_len = sum(len(line) + 1 for line in lines)
    body_budget = max(160, limit - prefix_len)
    lines.append(_truncate(item.content.strip(), body_budget))
    return "\n".join(lines)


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
) -> tuple[str, dict[str, Any]]:
    """构造注入提示词的素材上下文，返回 (文本, 统计信息)。"""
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
    header = _CONTEXT_HEADERS.get(stage, _CONTEXT_HEADERS["draft"])
    available = max(300, max_chars - len(header) - 8)
    per_item = max(180, available // len(items))
    blocks = [_render_block(item, per_item) for item in items]
    section = header + "\n\n" + "\n\n".join(blocks)
    return section, {
        "included": True,
        "chars": len(section),
        "titles": [item.title for item in items],
        "stages": [item.stage for item in items],
        "warnings": warnings,
    }


def build_draft_materials_context(
    session: Session, project_id: str, *, max_chars: int = 1800
) -> tuple[str, dict[str, Any]]:
    return build_stage_materials_context(
        session, project_id, "draft", include_sample=True, max_chars=max_chars
    )


def build_repair_materials_context(
    session: Session, project_id: str, *, max_chars: int = 1800
) -> tuple[str, dict[str, Any]]:
    return build_stage_materials_context(
        session, project_id, "polish", include_sample=True, max_chars=max_chars
    )


def build_inspiration_materials_context(
    session: Session, project_id: str, *, max_chars: int = 1400
) -> tuple[str, dict[str, Any]]:
    return build_stage_materials_context(
        session, project_id, "inspiration", include_sample=False, max_chars=max_chars
    )


def build_polish_materials_context(
    session: Session,
    project_id: str,
    *,
    material_id: str | None = None,
    max_chars: int = 1800,
) -> tuple[str, dict[str, Any]]:
    return build_stage_materials_context(
        session,
        project_id,
        "polish",
        include_sample=True,
        max_chars=max_chars,
        material_id=material_id,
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