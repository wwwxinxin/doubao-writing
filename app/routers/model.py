from __future__ import annotations

import httpx
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.config import settings
from app.llm.gateway import (
    ModelNotConfiguredError,
    ModelResponseError,
    format_model_error,
    llm_gateway,
)
from app.services import model_config_service

router = APIRouter()


class ModelConfigUpdate(BaseModel):
    api_key: str | None = Field(default=None, max_length=500)
    base_url: str = Field(min_length=8, max_length=500)
    model: str = Field(min_length=1, max_length=200)
    fast_model: str | None = Field(default=None, max_length=200)
    strong_model: str | None = Field(default=None, max_length=200)
    escalation_model: str | None = Field(default=None, max_length=200)
    timeout: int = Field(default=120, ge=5, le=600)
    reasoning_effort: Literal["", "minimal", "low", "medium", "high"] | None = None

    @field_validator(
        "api_key", "base_url", "model", "fast_model", "strong_model", "escalation_model"
    )
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        value = value.rstrip("/")
        if not (value.startswith("http://") or value.startswith("https://")):
            raise ValueError("Base URL 必须以 http:// 或 https:// 开头")
        return value

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        if not value:
            raise ValueError("模型名称不能为空")
        return value


@router.get("/status")
def model_status():
    return model_config_service.get_config_status()


@router.put("/config")
def update_model_config(payload: ModelConfigUpdate):
    try:
        return model_config_service.save_config(
            api_key=payload.api_key or None,
            base_url=payload.base_url,
            model=payload.model,
            fast_model=payload.fast_model,
            strong_model=payload.strong_model,
            escalation_model=payload.escalation_model,
            timeout=payload.timeout,
            reasoning_effort=payload.reasoning_effort,
        )
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"写入 .env 失败：{exc}") from exc


@router.post("/test")
async def test_model():
    if not settings.openai_api_key:
        raise HTTPException(
            status_code=400,
            detail="未配置 API Key，请点击“模型设置”填写，或在 .env 中配置 OPENAI_API_KEY。",
        )
    if not settings.default_model:
        raise HTTPException(
            status_code=400,
            detail="未配置模型名称，请点击“模型设置”填写 DEFAULT_MODEL。",
        )

    try:
        content, usage = await llm_gateway.chat(
            [
                {"role": "system", "content": "你是连接测试助手，只回复 pong。"},
                {"role": "user", "content": "ping"},
            ],
            temperature=0,
            # 推理型模型会先消耗思考 token，额度太小会出现“只思考、不输出正文”。
            max_tokens=512,
        )
        return {
            "ok": True,
            "model": settings.default_model,
            "base_url": settings.openai_base_url,
            "reply": content[:80],
            "usage": usage,
        }
    except ModelNotConfiguredError as exc:
        raise HTTPException(
            status_code=400,
            detail=format_model_error(exc),
        ) from exc
    except ModelResponseError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=format_model_error(
                exc,
                base_url=settings.openai_base_url,
                model=settings.default_model,
            ),
        ) from exc
