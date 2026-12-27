from __future__ import annotations

import importlib
import re
import threading
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from app.models import PromptOverride

# 只注册豆包写作自己的提示词；墨蜂提示词原文不进入本注册表。
PROMPT_SPECS: list[dict[str, str]] = [
    {
        "id": "draft_system",
        "module": "app.agents.draft_agent",
        "attr": "DEFAULT_SYSTEM_PROMPT",
        "label": "正文生成",
        "group": "写作生成",
        "description": "根据已批准施工蓝图流式生成章节正文。",
    },
    {
        "id": "review_system",
        "module": "app.agents.review_agent",
        "attr": "DEFAULT_REVIEW_SYSTEM_PROMPT",
        "label": "AI 审稿",
        "group": "审稿修复",
        "description": "检查蓝图符合度、连续性、人物、节奏、伏笔与文风并输出 JSON。",
    },
    {
        "id": "fix_system",
        "module": "app.agents.review_agent",
        "attr": "DEFAULT_FIX_SYSTEM_PROMPT",
        "label": "正文修复",
        "group": "审稿修复",
        "description": "根据审稿意见与蓝图输出完整修订正文。",
    },
    {
        "id": "fix_targeted_system",
        "module": "app.agents.review_agent",
        "attr": "DEFAULT_TARGETED_FIX_SYSTEM_PROMPT",
        "label": "正文局部修复",
        "group": "审稿修复",
        "description": "只输出片段补丁，仅替换问题句段，其余原文逐字保留；无法局部修复时回退整章修复。",
    },
    {
        "id": "length_compress_system",
        "module": "app.agents.review_agent",
        "attr": "DEFAULT_COMPRESS_SYSTEM_PROMPT",
        "label": "篇幅压缩",
        "group": "审稿修复",
        "description": "只对超长正文做删减压缩，保留必写事件、关键证据、人物动机与章末钩子。",
    },
    {
        "id": "blueprint_system",
        "module": "app.agents.blueprint_agent",
        "attr": "DEFAULT_SYSTEM_PROMPT",
        "label": "章节施工蓝图",
        "group": "结构规划",
        "description": "生成单章施工蓝图 JSON，包含功能类型、场景、人物变化、伏笔操作与章末钩子。",
    },
    {
        "id": "outline_l1_system",
        "module": "app.agents.outline_agent",
        "attr": "DEFAULT_L1_SYSTEM_PROMPT",
        "label": "L1 总纲",
        "group": "结构规划",
        "description": "生成全书主线、人物弧光与分卷骨架。",
    },
    {
        "id": "planning_l2_system",
        "module": "app.agents.planning_agent",
        "attr": "DEFAULT_L2_SYSTEM_PROMPT",
        "label": "L2 卷纲",
        "group": "结构规划",
        "description": "把 L1 总纲拆成卷级目标与推进节点。",
    },
    {
        "id": "planning_chapter_plan_system",
        "module": "app.agents.planning_agent",
        "attr": "DEFAULT_CHAPTER_PLAN_SYSTEM_PROMPT",
        "label": "章节规划",
        "group": "结构规划",
        "description": "把已批准卷纲拆成章节规划并同步章节列表。",
    },
    {
        "id": "recap_system",
        "module": "app.agents.recap_agent",
        "attr": "DEFAULT_SYSTEM_PROMPT",
        "label": "章节回顾",
        "group": "资料整理",
        "description": "从正文提炼可供后续章节使用的章节回顾草稿。",
    },
    {
        "id": "fact_extract_system",
        "module": "app.agents.fact_agent",
        "attr": "DEFAULT_SYSTEM_PROMPT",
        "label": "事实抽取",
        "group": "资料整理",
        "description": "抽取事实、状态变化、伏笔埋设/推进/回收事件。",
    },
    {
        "id": "inspiration_premise_system",
        "module": "app.agents.inspiration_agent",
        "attr": "DEFAULT_PREMISE_REVIEW_SYSTEM_PROMPT",
        "label": "故事概要审改",
        "group": "灵感策划",
        "description": "审改故事概要并给出修改稿。",
    },
    {
        "id": "inspiration_volume_system",
        "module": "app.agents.inspiration_agent",
        "attr": "DEFAULT_VOLUME_PLAN_SYSTEM_PROMPT",
        "label": "卷目标推演",
        "group": "灵感策划",
        "description": "根据故事概要提出各卷目标与推进安排。",
    },
    {
        "id": "polish_system",
        "module": "app.agents.materials_agent",
        "attr": "DEFAULT_SYSTEM_PROMPT",
        "label": "正文润色",
        "group": "写作生成",
        "description": "按选定素材模板润色当前章节正文。",
    },
    {
        "id": "reverse_analysis_system",
        "module": "app.agents.reverse_analysis_agent",
        "attr": "DEFAULT_SYSTEM_PROMPT",
        "label": "反向拆书",
        "group": "分析报告",
        "description": "基于章节回顾、事实与伏笔资料生成拆书分析报告。",
    },
    {
        "id": "submission_outline_system",
        "module": "app.agents.submission_agent",
        "attr": "DEFAULT_SYSTEM_PROMPT",
        "label": "投稿大纲",
        "group": "投稿资料",
        "description": "把作品资料整理成可直接投稿的作品介绍与大纲。",
    },
    {
        "id": "semantic_search_system",
        "module": "app.agents.search_agent",
        "attr": "DEFAULT_SYSTEM_PROMPT",
        "label": "AI 语义检索",
        "group": "检索",
        "description": "理解搜索意图、扩展关键词、排序候选片段与零命中召回。",
    },
]

_SPEC_BY_ID = {spec["id"]: spec for spec in PROMPT_SPECS}
_PLACEHOLDER_RE = re.compile(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})")
_cache: dict[str, dict[str, Any]] | None = None
_cache_lock = threading.RLock()


def reset_prompt_cache() -> None:
    global _cache
    with _cache_lock:
        _cache = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def extract_placeholders(text: str) -> list[str]:
    return sorted(set(_PLACEHOLDER_RE.findall(text or "")))


def validate_prompt_content(
    content: str,
    default_text: str,
    *,
    extra_placeholders: list[str] | None = None,
) -> list[str]:
    """校验提示词骨架：非空、括号成对、默认占位符不可丢、不可新增未定义占位符。"""
    value = (content or "").strip()
    if not value:
        raise ValueError("提示词内容不能为空")
    if len(value) > 200_000:
        raise ValueError("提示词内容不能超过 200000 字")

    stripped = value.replace("{{", "").replace("}}", "")
    if stripped.count("{") != stripped.count("}"):
        raise ValueError("花括号不成对；如只是普通中文说明，请避免使用单个花括号")

    required = set(extract_placeholders(default_text)) | set(extra_placeholders or [])
    found = set(extract_placeholders(value))
    missing = sorted(required - found)
    if missing:
        raise ValueError(f"缺少占位符：{', '.join('{' + name + '}' for name in missing)}")
    unknown = sorted(found - required)
    if unknown:
        raise ValueError(f"包含未定义占位符：{', '.join('{' + name + '}' for name in unknown)}")
    return sorted(required)


def _load_default_text(spec: dict[str, str]) -> str:
    module = importlib.import_module(spec["module"])
    value = getattr(module, spec["attr"], None)
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"提示词默认值缺失：{spec['id']}")
    return value.strip()


def _reload_cache(session: Session | None = None) -> dict[str, dict[str, Any]]:
    global _cache
    with _cache_lock:
        if session is not None:
            rows = list(session.exec(select(PromptOverride)).all())
        else:
            from app.database import engine

            with Session(engine) as read_session:
                rows = list(read_session.exec(select(PromptOverride)).all())
        loaded: dict[str, dict[str, Any]] = {}
        for row in rows:
            loaded[row.prompt_id] = {
                "id": row.prompt_id,
                "row_id": row.id,
                "label": row.label,
                "group": row.group,
                "description": row.description,
                "default_text": row.default_text,
                "override_text": row.override_text,
                "enabled": bool(row.enabled),
                "updated_at": row.updated_at,
            }
        _cache = loaded
        return loaded


def _ensure_cache() -> dict[str, dict[str, Any]]:
    if _cache is None:
        _reload_cache()
    return _cache or {}


def ensure_prompt_snapshots(session: Session) -> list[PromptOverride]:
    """为注册表中的提示词补齐默认快照，并让默认值跟随当前代码版本。

    用户自己的覆盖内容与启用/停用状态保持不变；如果旧库里没有真正自定义
    （覆盖为空或等于旧默认值），则保留默认状态并同步到新默认值。
    """
    existing = {
        row.prompt_id: row
        for row in session.exec(select(PromptOverride)).all()
    }
    changed = False
    for spec in PROMPT_SPECS:
        row = existing.get(spec["id"])
        default_text = _load_default_text(spec)
        if row is None:
            row = PromptOverride(
                prompt_id=spec["id"],
                label=spec["label"],
                group=spec["group"],
                description=spec["description"],
                default_text=default_text,
                override_text="",
                enabled=True,
            )
            session.add(row)
            changed = True
            continue
        old_default = (row.default_text or "").strip()
        old_override = (row.override_text or "").strip()
        row_changed = False
        if row.label != spec["label"]:
            row.label = spec["label"]
            row_changed = True
        if row.group != spec["group"]:
            row.group = spec["group"]
            row_changed = True
        if row.description != spec["description"]:
            row.description = spec["description"]
            row_changed = True
        if old_default != default_text:
            row.default_text = default_text
            row_changed = True
            # 旧版保存的“覆盖”如果只是旧默认原文，升级后不应被误当成自定义。
            if old_override and old_override == old_default:
                row.override_text = ""
        if row_changed:
            session.add(row)
            changed = True
    if changed:
        session.commit()
    rows = list(session.exec(select(PromptOverride)).all())
    _reload_cache(session)
    return rows


def _get_row(session: Session, prompt_id: str) -> PromptOverride:
    ensure_prompt_snapshots(session)
    row = session.exec(
        select(PromptOverride).where(PromptOverride.prompt_id == prompt_id)
    ).first()
    if row is None:
        raise KeyError("提示词不存在")
    return row


def _serialize(row: PromptOverride) -> dict[str, Any]:
    spec = _SPEC_BY_ID.get(row.prompt_id, {})
    default_text = row.default_text or ""
    override_text = row.override_text or ""
    is_overridden = bool(override_text.strip()) and override_text.strip() != default_text.strip()
    effective_text = override_text if row.enabled and is_overridden else default_text
    placeholders = extract_placeholders(default_text)
    return {
        "id": row.prompt_id,
        "label": row.label,
        "group": row.group,
        "order": [item["id"] for item in PROMPT_SPECS].index(row.prompt_id)
        if row.prompt_id in _SPEC_BY_ID
        else 999,
        "description": row.description,
        "default_text": default_text,
        "override_text": override_text if is_overridden else "",
        "effective_text": effective_text,
        "enabled": bool(row.enabled),
        "is_overridden": is_overridden,
        "is_custom": is_overridden and bool(row.enabled),
        "disabled": not bool(row.enabled),
        "placeholders": placeholders,
        "default_chars": len(default_text),
        "override_chars": len(override_text),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "source_module": spec.get("module", ""),
    }


def list_prompt_entries(session: Session) -> dict[str, Any]:
    rows = ensure_prompt_snapshots(session)
    by_id = {row.prompt_id: row for row in rows}
    items: list[dict[str, Any]] = []
    for spec in PROMPT_SPECS:
        row = by_id.get(spec["id"])
        if row is not None:
            items.append(_serialize(row))
    items.sort(key=lambda item: (item["order"], item["id"]))

    groups: list[dict[str, Any]] = []
    group_map: dict[str, dict[str, Any]] = {}
    for item in items:
        group = group_map.setdefault(
            item["group"],
            {
                "name": item["group"],
                "items": 0,
                "overridden": 0,
                "disabled": 0,
                "prompt_ids": [],
            },
        )
        group["items"] += 1
        group["overridden"] += int(item["is_overridden"])
        group["disabled"] += int(item["disabled"])
        group["prompt_ids"].append(item["id"])
        if group not in groups:
            groups.append(group)

    stats = {
        "total": len(items),
        "overridden": sum(1 for item in items if item["is_overridden"]),
        "disabled": sum(1 for item in items if item["disabled"]),
        "groups": len(groups),
    }
    return {"items": items, "groups": groups, "stats": stats}


def update_prompt(
    session: Session,
    prompt_id: str,
    *,
    content: str | None = None,
    enabled: bool | None = None,
) -> dict[str, Any]:
    try:
        row = _get_row(session, prompt_id)
    except KeyError as exc:
        raise LookupError(str(exc)) from exc

    if content is not None:
        normalized = content.strip()
        if normalized:
            validate_prompt_content(normalized, row.default_text)
            if normalized == (row.default_text or "").strip():
                row.override_text = ""
            else:
                row.override_text = normalized
        else:
            # 空内容视为恢复默认，避免留下空覆盖导致模型收到空系统提示词。
            row.override_text = ""

    if enabled is not None:
        row.enabled = bool(enabled)

    row.updated_at = _utcnow()
    session.add(row)
    session.commit()
    session.refresh(row)
    _reload_cache(session)
    return _serialize(row)


def reset_prompt(session: Session, prompt_id: str) -> dict[str, Any]:
    try:
        row = _get_row(session, prompt_id)
    except KeyError as exc:
        raise LookupError(str(exc)) from exc
    row.override_text = ""
    row.enabled = True
    row.updated_at = _utcnow()
    session.add(row)
    session.commit()
    session.refresh(row)
    _reload_cache(session)
    return _serialize(row)


def reset_all_prompts(session: Session) -> dict[str, Any]:
    rows = ensure_prompt_snapshots(session)
    for row in rows:
        if row.prompt_id in _SPEC_BY_ID:
            row.override_text = ""
            row.enabled = True
            row.updated_at = _utcnow()
            session.add(row)
    session.commit()
    _reload_cache(session)
    return list_prompt_entries(session)


def get_prompt(prompt_id: str, default_text: str) -> str:
    """读取当前生效提示词。未覆盖或已停用时返回代码里的默认提示词。"""
    cache = _ensure_cache()
    row = cache.get(prompt_id)
    if row is None:
        return default_text
    if row.get("enabled") and str(row.get("override_text") or "").strip():
        override = str(row["override_text"]).strip()
        if override != str(row.get("default_text") or "").strip():
            return override
    snapshot = str(row.get("default_text") or "").strip()
    return snapshot or default_text