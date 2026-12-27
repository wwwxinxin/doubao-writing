from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.database import get_session
from app.services import generation_settings_service

router = APIRouter()


class GenerationSettingsRequest(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)


@router.get("")
def get_generation_settings(session: Session = Depends(get_session)):
    # 保证表已创建；读取本身不依赖本地 session，但保留依赖方便首次初始化。
    _ = session
    return generation_settings_service.serialize_settings()


@router.put("")
def update_generation_settings(
    payload: GenerationSettingsRequest,
    session: Session = Depends(get_session),
):
    try:
        generation_settings_service.save_config(session, payload.config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return generation_settings_service.serialize_settings()


@router.post("/reset")
def reset_generation_settings(session: Session = Depends(get_session)):
    generation_settings_service.reset_config(session)
    return generation_settings_service.serialize_settings()