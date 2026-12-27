from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.database import get_session
from app.services import prompt_registry_service

router = APIRouter()


class PromptUpdateRequest(BaseModel):
    content: str | None = Field(default=None, max_length=200_000)
    enabled: bool | None = None


@router.get("")
def list_prompts(session: Session = Depends(get_session)):
    try:
        return prompt_registry_service.list_prompt_entries(session)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.put("/{prompt_id}")
def update_prompt(
    prompt_id: str,
    payload: PromptUpdateRequest,
    session: Session = Depends(get_session),
):
    try:
        return prompt_registry_service.update_prompt(
            session,
            prompt_id,
            content=payload.content,
            enabled=payload.enabled,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{prompt_id}/reset")
def reset_prompt(prompt_id: str, session: Session = Depends(get_session)):
    try:
        return prompt_registry_service.reset_prompt(session, prompt_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/reset-all")
def reset_all_prompts(session: Session = Depends(get_session)):
    return prompt_registry_service.reset_all_prompts(session)