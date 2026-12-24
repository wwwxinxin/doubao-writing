from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone


class GenerationCancelled(Exception):
    """作者主动取消了正在进行的流式生成。"""


@dataclass
class CancelToken:
    chapter_id: str
    operation: str
    created_at: datetime
    job_id: str | None = None

    def __post_init__(self) -> None:
        self._event = asyncio.Event()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise GenerationCancelled("生成已取消")


_tokens: dict[str, CancelToken] = {}


def register(
    chapter_id: str,
    operation: str,
    job_id: str | None = None,
) -> CancelToken | None:
    """注册章节级生成令牌；同一章节同时只允许一个流式写操作。"""
    if chapter_id in _tokens:
        return None
    token = CancelToken(
        chapter_id=chapter_id,
        operation=operation,
        created_at=datetime.now(timezone.utc),
        job_id=job_id,
    )
    _tokens[chapter_id] = token
    return token


def get_active(chapter_id: str) -> CancelToken | None:
    return _tokens.get(chapter_id)


def unregister(chapter_id: str, token: CancelToken) -> None:
    current = _tokens.get(chapter_id)
    if current is token:
        _tokens.pop(chapter_id, None)


def request_cancel(chapter_id: str) -> CancelToken | None:
    token = _tokens.get(chapter_id)
    if token is not None:
        token.cancel()
    return token
