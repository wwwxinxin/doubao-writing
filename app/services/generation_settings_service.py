from __future__ import annotations

import copy
import json
import math
import threading
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session

from app import config as app_config
from app.models import GenerationSettings

DEFAULT_FORBIDDEN_WORDS = [
    "空气仿佛凝固",
    "嘴角勾起一抹",
    "不由自主地",
    "仿佛在诉说着",
]
DEFAULT_META_PHRASES = [
    "作为AI",
    "作为人工智能",
    "作为语言模型",
    "作为一个AI",
    "以下是正文",
    "以下是本章",
    "根据施工蓝图",
    "根据蓝图",
    "用户要求",
    "提示词",
    "本章将",
    "本篇小说",
    "希望这对你有帮助",
]

DEFAULT_CONFIG: dict[str, Any] = {
    "max_output_tokens": 12000,
    "concurrency": 2,
    "timeout_seconds": None,
    "chapter_min_words": 2500,
    "chapter_max_words": 3500,
    "context_token_limit": 6000,
    "repair_view_chars": 12000,
    "context_max_entities": 30,
    "context_max_foreshadows": 40,
    "context_semantic_enabled": False,
    "project_token_budget": 0,
    "chapter_token_budget": 0,
    "context_cache_ttl_seconds": 60,
    "precheck_enabled": True,
    "precheck_short_circuit": True,
    "review_consensus_recheck": True,
    "precheck_forbidden_words": list(DEFAULT_FORBIDDEN_WORDS),
    "precheck_meta_phrases": list(DEFAULT_META_PHRASES),
    "precheck_title_max_chars": 40,
    "precheck_foreshadow_plant_quota": 3,
    "overrides": [],
}

NUMERIC_RULES: dict[str, tuple[int, int]] = {
    "max_output_tokens": (256, 64000),
    "concurrency": (1, 8),
    "chapter_min_words": (300, 20000),
    "chapter_max_words": (300, 20000),
    "context_token_limit": (800, 64000),
    "project_token_budget": (0, 100000000),
    "chapter_token_budget": (0, 10000000),
    "context_cache_ttl_seconds": (0, 3600),
    "repair_view_chars": (1000, 100000),
    "context_max_entities": (1, 100),
    "context_max_foreshadows": (1, 120),
    "precheck_title_max_chars": (4, 120),
    "precheck_foreshadow_plant_quota": (0, 20),
}
TIMEOUT_RANGE = (5, 600)
OVERRIDE_KEYS = (
    "max_output_tokens",
    "concurrency",
    "timeout_seconds",
    "chapter_min_words",
    "chapter_max_words",
    "context_token_limit",
    "repair_view_chars",
    "context_max_entities",
    "context_max_foreshadows",
)
LIST_RULES = {
    "precheck_forbidden_words": 80,
    "precheck_meta_phrases": 60,
}
FRIENDLY_NAMES = {
    "max_output_tokens": "输出上限",
    "concurrency": "并发数",
    "timeout_seconds": "超时时间",
    "chapter_min_words": "章节最小字数",
    "chapter_max_words": "章节最大字数",
    "context_token_limit": "上下文 token 上限",
    "project_token_budget": "项目 token 预算",
    "chapter_token_budget": "单章 token 预算",
    "context_cache_ttl_seconds": "上下文缓存秒数",
    "repair_view_chars": "修复视图字数",
    "context_max_entities": "上下文实体上限",
    "context_max_foreshadows": "上下文伏笔上限",
    "precheck_title_max_chars": "标题最大长度",
    "precheck_foreshadow_plant_quota": "新埋伏笔配额",
    "precheck_enabled": "启用本地前置检查",
    "precheck_short_circuit": "预检发现 major 时跳过模型审稿",
    "review_consensus_recheck": "审稿接近通过线时二次复判",
    "context_semantic_enabled": "启用 AI 语义上下文召回",
    "precheck_forbidden_words": "禁用词",
    "precheck_meta_phrases": "元叙述 / 提示词泄漏词",
}

_cache: dict[str, Any] | None = None
_cache_lock = threading.RLock()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _coerce_integer(value: Any, message: str) -> int:
    """严格解析整数：接受整数、整数值浮点或整数字符串，拒绝小数、NaN、无穷。"""
    if isinstance(value, bool) or value is None:
        raise ValueError(message)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(message)
        return int(value)
    text = str(value).strip()
    if not text:
        raise ValueError(message)
    try:
        return int(text)
    except ValueError:
        pass
    try:
        number = float(text)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(message) from exc
    if not math.isfinite(number) or not number.is_integer():
        raise ValueError(message)
    return int(number)


def _to_int(value: Any, field: str, min_value: int, max_value: int) -> int:
    name = FRIENDLY_NAMES.get(field, field)
    number = _coerce_integer(value, f"{name} 必须是整数")
    if number < min_value or number > max_value:
        raise ValueError(f"{name} 需在 {min_value}–{max_value} 之间")
    return number


def _normalize_timeout(value: Any) -> int | None:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    if isinstance(value, bool):
        raise ValueError("超时时间 必须是空值或整数秒")
    number = _coerce_integer(value, "超时时间 必须是空值或整数秒")
    if number == 0:
        return None
    if number < TIMEOUT_RANGE[0] or number > TIMEOUT_RANGE[1]:
        raise ValueError(
            f"超时时间 需留空（跟随模型设置）或在 {TIMEOUT_RANGE[0]}–{TIMEOUT_RANGE[1]} 秒之间"
        )
    return number


def _normalize_bool(value: Any, field: str) -> bool:
    name = FRIENDLY_NAMES.get(field, field)
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "1", "yes", "on"}:
            return True
        if text in {"false", "0", "no", "off"}:
            return False
    raise ValueError(f"{name} 必须是布尔值")


def _normalize_word_list(value: Any, field: str, limit: int) -> list[str]:
    name = FRIENDLY_NAMES.get(field, field)
    if value is None:
        return []
    if isinstance(value, str):
        raw_items = re_split_words(value)
    elif isinstance(value, list):
        raw_items = value
    else:
        raise ValueError(f"{name} 必须是字符串列表")
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if item is None:
            continue
        if not isinstance(item, str):
            raise ValueError(f"{name} 必须是字符串列表")
        text = item.strip()
        if not text:
            continue
        if len(text) > limit:
            raise ValueError(f"词条「{text[:20]}…」过长，最多 {limit} 字")
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
        if len(result) > 120:
            raise ValueError(f"{name}最多 120 条")
    return result


def re_split_words(value: str) -> list[str]:
    normalized = value.replace("，", ",").replace("；", ",").replace(";", ",")
    normalized = normalized.replace("、", ",").replace("\n", ",").replace("\r", ",")
    return normalized.split(",")


def _normalize_override(entry: Any, index: int) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise ValueError(f"第 {index + 1} 条覆盖必须是对象")
    scope = str(entry.get("scope") or "").strip().lower()
    if scope not in {"provider", "model"}:
        raise ValueError(f"第 {index + 1} 条覆盖的 scope 只能是 provider 或 model")
    match = str(entry.get("match") or "").strip()
    if not match:
        raise ValueError(f"第 {index + 1} 条覆盖缺少匹配值")
    if len(match) > 160:
        raise ValueError(f"第 {index + 1} 条覆盖匹配值过长")
    raw_values = entry.get("values")
    if not isinstance(raw_values, dict) or not raw_values:
        raise ValueError(f"第 {index + 1} 条覆盖至少需要设置一个参数")
    values: dict[str, Any] = {}
    for key, value in raw_values.items():
        if key not in OVERRIDE_KEYS:
            raise ValueError(f"第 {index + 1} 条覆盖不支持参数：{key}")
        if value is None or (isinstance(value, str) and value.strip() == ""):
            if key == "timeout_seconds":
                values[key] = None
                continue
            raise ValueError(f"第 {index + 1} 条覆盖的 {FRIENDLY_NAMES.get(key, key)} 不能为空")
        if key == "timeout_seconds":
            values[key] = _normalize_timeout(value)
        else:
            low, high = NUMERIC_RULES[key]
            values[key] = _to_int(value, key, low, high)
    if (
        "chapter_min_words" in values
        and "chapter_max_words" in values
        and values["chapter_min_words"] > values["chapter_max_words"]
    ):
        raise ValueError(f"第 {index + 1} 条覆盖的章节最小字数不能大于最大字数")
    return {"scope": scope, "match": match, "values": values}


def normalize_config(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("生成参数必须是 JSON 对象")
    config = copy.deepcopy(DEFAULT_CONFIG)
    for key in (
        "max_output_tokens",
        "concurrency",
        "chapter_min_words",
        "chapter_max_words",
        "context_token_limit",
        "project_token_budget",
        "chapter_token_budget",
        "context_cache_ttl_seconds",
        "repair_view_chars",
        "context_max_entities",
        "context_max_foreshadows",
        "precheck_title_max_chars",
        "precheck_foreshadow_plant_quota",
    ):
        if key in raw:
            low, high = NUMERIC_RULES[key]
            config[key] = _to_int(raw[key], key, low, high)
    if "timeout_seconds" in raw:
        config["timeout_seconds"] = _normalize_timeout(raw["timeout_seconds"])
    if "context_semantic_enabled" in raw:
        config["context_semantic_enabled"] = _normalize_bool(
            raw["context_semantic_enabled"], "context_semantic_enabled"
        )
    if "precheck_enabled" in raw:
        config["precheck_enabled"] = _normalize_bool(raw["precheck_enabled"], "precheck_enabled")
    if "precheck_short_circuit" in raw:
        config["precheck_short_circuit"] = _normalize_bool(
            raw["precheck_short_circuit"], "precheck_short_circuit"
        )
    if "review_consensus_recheck" in raw:
        config["review_consensus_recheck"] = _normalize_bool(
            raw["review_consensus_recheck"], "review_consensus_recheck"
        )
    for key, limit in LIST_RULES.items():
        if key in raw:
            config[key] = _normalize_word_list(raw[key], key, limit)
    if config["chapter_min_words"] > config["chapter_max_words"]:
        raise ValueError("章节最小字数不能大于章节最大字数")
    if "overrides" in raw:
        overrides_raw = raw["overrides"] or []
        if not isinstance(overrides_raw, list):
            raise ValueError("按供应商/模型覆盖必须是数组")
        if len(overrides_raw) > 30:
            raise ValueError("按供应商/模型覆盖最多 30 条")
        config["overrides"] = [
            _normalize_override(entry, index)
            for index, entry in enumerate(overrides_raw)
        ]
    for index, override in enumerate(config["overrides"]):
        values = override.get("values") or {}
        eff_min = values.get("chapter_min_words", config["chapter_min_words"])
        eff_max = values.get("chapter_max_words", config["chapter_max_words"])
        if eff_min > eff_max:
            raise ValueError(f"第 {index + 1} 条覆盖的章节最小字数不能大于章节最大字数")
    return config


def _db_load_config() -> dict[str, Any]:
    try:
        from sqlalchemy.exc import SQLAlchemyError
        from app.database import engine

        with Session(engine) as session:
            row = session.get(GenerationSettings, "global")
            if row is None or not (row.config_json or "").strip():
                return copy.deepcopy(DEFAULT_CONFIG)
            try:
                raw = json.loads(row.config_json)
                return normalize_config(raw)
            except (ValueError, TypeError, json.JSONDecodeError):
                return copy.deepcopy(DEFAULT_CONFIG)
    except (SQLAlchemyError, ImportError, ModuleNotFoundError):
        return copy.deepcopy(DEFAULT_CONFIG)


def reset_generation_settings_cache() -> None:
    global _cache
    with _cache_lock:
        _cache = None


def get_stored_config() -> dict[str, Any]:
    global _cache
    with _cache_lock:
        if _cache is None:
            _cache = _db_load_config()
        return copy.deepcopy(_cache)


def _apply_override(config: dict[str, Any], override: dict[str, Any]) -> None:
    for key, value in (override.get("values") or {}).items():
        if key in OVERRIDE_KEYS:
            config[key] = value


def get_effective_generation_config(
    *,
    base_url: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """返回当前全局配置叠加供应商/模型覆盖后的有效参数。"""
    config = get_stored_config()
    base = (base_url if base_url is not None else app_config.settings.openai_base_url or "").lower()
    model_name = (model if model is not None else app_config.settings.default_model or "").lower()
    overrides = config.get("overrides") or []
    # 先应用供应商覆盖，再应用模型覆盖，模型级覆盖优先级更高。
    for scope in ("provider", "model"):
        for override in overrides:
            if not isinstance(override, dict) or override.get("scope") != scope:
                continue
            match = str(override.get("match") or "").strip().lower()
            if not match:
                continue
            haystack = base if scope == "provider" else model_name
            if match in haystack:
                _apply_override(config, override)
    config["matched_overrides"] = [
        {
            "scope": item.get("scope"),
            "match": item.get("match"),
            "values": copy.deepcopy(item.get("values") or {}),
        }
        for item in overrides
        if isinstance(item, dict)
        and str(item.get("match") or "").strip().lower()
        and str(item.get("match")).strip().lower()
        in ((base if item.get("scope") == "provider" else model_name))
    ]
    if config.get("chapter_min_words") and config.get("chapter_max_words"):
        if config["chapter_min_words"] > config["chapter_max_words"]:
            config["chapter_min_words"] = config["chapter_max_words"]
    return config


def get_main_output_tokens(default: int = 12000) -> int:
    try:
        value = get_effective_generation_config().get("max_output_tokens")
        return max(256, int(value)) if value else default
    except Exception:  # noqa: BLE001 - 参数读取失败不能阻断正文生成
        return default


def save_config(session: Session, raw: Any) -> dict[str, Any]:
    config = normalize_config(raw)
    row = session.get(GenerationSettings, "global")
    now = _utcnow()
    if row is None:
        row = GenerationSettings(id="global", config_json=json.dumps(config, ensure_ascii=False), updated_at=now)
    else:
        row.config_json = json.dumps(config, ensure_ascii=False)
        row.updated_at = now
    session.add(row)
    session.commit()
    reset_generation_settings_cache()
    return config


def reset_config(session: Session) -> dict[str, Any]:
    row = session.get(GenerationSettings, "global")
    if row is not None:
        session.delete(row)
        session.commit()
    reset_generation_settings_cache()
    return copy.deepcopy(DEFAULT_CONFIG)


def serialize_settings(base_url: str | None = None, model: str | None = None) -> dict[str, Any]:
    stored = get_stored_config()
    effective = get_effective_generation_config(base_url=base_url, model=model)
    return {
        "config": stored,
        "defaults": copy.deepcopy(DEFAULT_CONFIG),
        "effective": effective,
        "context": {
            "base_url": base_url if base_url is not None else app_config.settings.openai_base_url,
            "model": model if model is not None else app_config.settings.default_model,
            "model_timeout": app_config.settings.model_timeout,
        },
        "stats": {
            "override_count": len(stored.get("overrides") or []),
            "matched_override_count": len(effective.get("matched_overrides") or []),
            "is_default": stored == DEFAULT_CONFIG,
        },
    }


def get_runtime_context_chars() -> int:
    """上下文 token 上限按约 1 token ≈ 1 汉字估算为字符预算。"""
    try:
        value = int(get_effective_generation_config().get("context_token_limit") or 6000)
        return max(800, min(64000, value))
    except Exception:  # noqa: BLE001
        return 6000


def get_repair_view_chars() -> int:
    try:
        value = int(get_effective_generation_config().get("repair_view_chars") or 12000)
        return max(1000, min(100000, value))
    except Exception:  # noqa: BLE001
        return 12000


def is_context_semantic_enabled() -> bool:
    try:
        return bool(get_effective_generation_config().get("context_semantic_enabled", False))
    except Exception:  # noqa: BLE001 - 参数读取失败时保持本地关键词召回
        return False


def is_review_consensus_enabled() -> bool:
    try:
        return bool(get_effective_generation_config().get("review_consensus_recheck", True))
    except Exception:  # noqa: BLE001 - 参数读取失败时保持启用
        return True


def get_precheck_config() -> dict[str, Any]:
    try:
        config = get_effective_generation_config()
    except Exception:  # noqa: BLE001
        config = copy.deepcopy(DEFAULT_CONFIG)
    return {
        "enabled": bool(config.get("precheck_enabled", True)),
        "short_circuit_on_major": bool(config.get("precheck_short_circuit", True)),
        "forbidden_words": list(config.get("precheck_forbidden_words") or []),
        "meta_phrases": list(config.get("precheck_meta_phrases") or []),
        "title_max_chars": int(config.get("precheck_title_max_chars") or 40),
        "foreshadow_plant_quota": int(config.get("precheck_foreshadow_plant_quota") or 3),
    }


def get_budget_config() -> dict[str, int]:
    try:
        config = get_effective_generation_config()
    except Exception:  # noqa: BLE001
        config = copy.deepcopy(DEFAULT_CONFIG)
    return {
        "project_token_budget": max(0, int(config.get("project_token_budget") or 0)),
        "chapter_token_budget": max(0, int(config.get("chapter_token_budget") or 0)),
    }


def get_context_cache_ttl_seconds() -> int:
    try:
        value = int(get_effective_generation_config().get("context_cache_ttl_seconds") or 0)
        return max(0, min(3600, value))
    except Exception:  # noqa: BLE001
        return 60