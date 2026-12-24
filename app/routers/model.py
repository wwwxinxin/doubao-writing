from __future__ import annotations

import httpx
from fastapi import APIRouter, HTTPException

from app.config import settings
from app.llm.gateway import ModelNotConfiguredError, llm_gateway

router = APIRouter()


@router.get("/status")
def model_status():
    return {
        "configured": bool(settings.openai_api_key and settings.default_model),
        "base_url": settings.openai_base_url,
        "model": settings.default_model or None,
    }


@router.post("/test")
async def test_model():
    if not settings.openai_api_key:
        raise HTTPException(status_code=400, detail="未配置 OPENAI_API_KEY，请先复制 .env.example 为 .env 并填写密钥。")
    if not settings.default_model:
        raise HTTPException(status_code=400, detail="未配置 DEFAULT_MODEL，请在 .env 中填写模型名称。")

    try:
        content, usage = await llm_gateway.chat(
            [
                {"role": "system", "content": "你是连接测试助手，只回复 pong。"},
                {"role": "user", "content": "ping"},
            ],
            temperature=0,
            max_tokens=8,
        )
        return {
            "ok": True,
            "model": settings.default_model,
            "base_url": settings.openai_base_url,
            "reply": content[:80],
            "usage": usage,
        }
    except ModelNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:500] if exc.response is not None else str(exc)
        raise HTTPException(
            status_code=502,
            detail=f"模型接口返回错误 {exc.response.status_code if exc.response else ''}：{detail}",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"无法连接模型接口：{exc}") from exc
