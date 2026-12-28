from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from app.config import APP_HOME, settings
from app.llm.gateway import llm_gateway

ENV_PATH = APP_HOME / ".env"

MODEL_ENV_KEYS = {
    "api_key": "OPENAI_API_KEY",
    "base_url": "OPENAI_BASE_URL",
    "model": "DEFAULT_MODEL",
    "fast_model": "FAST_MODEL",
    "strong_model": "STRONG_MODEL",
    "escalation_model": "ESCALATION_MODEL",
    "timeout": "MODEL_TIMEOUT",
    "reasoning_effort": "MODEL_REASONING_EFFORT",
}


def mask_api_key(api_key: str | None) -> str | None:
    if not api_key:
        return None
    if len(api_key) <= 10:
        return "****"
    return f"{api_key[:3]}…{api_key[-4:]}"


def environment_overrides() -> dict[str, bool]:
    """系统环境变量优先级高于 .env，保存文件后重启仍可能被其覆盖。"""
    return {
        field: env_key in os.environ
        for field, env_key in MODEL_ENV_KEYS.items()
    }


def read_env_values(path: Path = ENV_PATH) -> dict[str, str]:
    if not path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def _env_key_from_line(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        return None
    if stripped.startswith("export "):
        stripped = stripped[len("export ") :].lstrip()
    key = stripped.split("=", 1)[0].strip()
    return key or None


def update_env_file(updates: dict[str, str], path: Path = ENV_PATH) -> None:
    """更新 .env 中的指定键，尽量保留注释和其他配置。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pending = dict(updates)
    replaced: set[str] = set()

    for index, line in enumerate(lines):
        key = _env_key_from_line(line)
        if key in pending:
            value = pending.pop(key)
            lines[index] = f"{key}={json.dumps(value, ensure_ascii=False)}"
            replaced.add(key)

    if pending:
        if lines and lines[-1].strip():
            lines.append("")
        for key, value in pending.items():
            lines.append(f"{key}={json.dumps(value, ensure_ascii=False)}")

    temporary_path = path.with_name(f"{path.name}.tmp")
    temporary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(temporary_path, path)


def apply_runtime_config(
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    fast_model: str | None = None,
    strong_model: str | None = None,
    escalation_model: str | None = None,
    timeout: int | None = None,
    reasoning_effort: str | None = None,
) -> None:
    if api_key is not None:
        settings.openai_api_key = api_key
        llm_gateway.api_key = api_key
    if base_url is not None:
        settings.openai_base_url = base_url
        llm_gateway.base_url = base_url.rstrip("/")
    if model is not None:
        settings.default_model = model
        llm_gateway.model = model
    if fast_model is not None:
        settings.fast_model = fast_model.strip()
    if strong_model is not None:
        settings.strong_model = strong_model.strip()
    if escalation_model is not None:
        settings.escalation_model = escalation_model.strip()
    if timeout is not None:
        settings.model_timeout = timeout
        llm_gateway.timeout = timeout
    if reasoning_effort is not None:
        settings.model_reasoning_effort = reasoning_effort.strip()


def get_config_status() -> dict[str, Any]:
    return {
        "configured": bool(settings.openai_api_key and settings.default_model),
        "has_api_key": bool(settings.openai_api_key),
        "api_key_masked": mask_api_key(settings.openai_api_key),
        "base_url": settings.openai_base_url,
        "model": settings.default_model or "",
        "fast_model": settings.fast_model or "",
        "strong_model": settings.strong_model or "",
        "escalation_model": settings.escalation_model or "",
        "routing": {
            "draft": llm_gateway.resolve_model_name("draft"),
            "review": llm_gateway.resolve_model_name("review"),
            "escalation": llm_gateway.resolve_model_name("review", escalate=True),
        },
        "timeout": settings.model_timeout,
        "reasoning_effort": settings.model_reasoning_effort or "",
        "env_overrides": environment_overrides(),
        "env_path": str(ENV_PATH),
    }


def save_config(
    *,
    base_url: str,
    model: str,
    timeout: int,
    api_key: str | None = None,
    fast_model: str | None = None,
    strong_model: str | None = None,
    escalation_model: str | None = None,
    reasoning_effort: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    target_path = path or ENV_PATH
    updates = {
        MODEL_ENV_KEYS["base_url"]: base_url.rstrip("/"),
        MODEL_ENV_KEYS["model"]: model.strip(),
        MODEL_ENV_KEYS["timeout"]: str(timeout),
    }
    if api_key:
        updates[MODEL_ENV_KEYS["api_key"]] = api_key.strip()
    if fast_model is not None:
        updates[MODEL_ENV_KEYS["fast_model"]] = fast_model.strip()
    if strong_model is not None:
        updates[MODEL_ENV_KEYS["strong_model"]] = strong_model.strip()
    if escalation_model is not None:
        updates[MODEL_ENV_KEYS["escalation_model"]] = escalation_model.strip()
    if reasoning_effort is not None:
        updates[MODEL_ENV_KEYS["reasoning_effort"]] = reasoning_effort.strip()

    update_env_file(updates, target_path)
    apply_runtime_config(
        api_key=api_key.strip() if api_key else None,
        base_url=base_url,
        model=model,
        fast_model=fast_model,
        strong_model=strong_model,
        escalation_model=escalation_model,
        timeout=timeout,
        reasoning_effort=reasoning_effort,
    )
    return get_config_status()
