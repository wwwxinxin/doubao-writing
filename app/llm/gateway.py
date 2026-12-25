from __future__ import annotations

import asyncio
import json
import math
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from app.config import settings


class ModelNotConfiguredError(RuntimeError):
    pass


RETRYABLE_STATUS_CODES = {408, 409, 429, 500, 502, 503, 504}
DEFAULT_MAX_ATTEMPTS = 3
MAX_RETRY_DELAY_SECONDS = 8.0


class LLMGateway:
    """OpenAI 兼容聊天接口网关。

    后续在这里统一处理重试、限流、计费、Trace、模型降级和流式输出。
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int | None = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> None:
        self.api_key = api_key if api_key is not None else settings.openai_api_key
        self.base_url = (base_url or settings.openai_base_url).rstrip("/")
        self.model = model or settings.default_model
        self.timeout = timeout or settings.model_timeout
        self.max_attempts = max(1, max_attempts)

    def ensure_configured(self) -> None:
        if not self.api_key:
            raise ModelNotConfiguredError("未配置 OPENAI_API_KEY")
        if not self.model:
            raise ModelNotConfiguredError("未配置 DEFAULT_MODEL")

    @staticmethod
    def _retry_delay_seconds(
        response: httpx.Response | None,
        attempt: int,
    ) -> float:
        """优先使用供应商 Retry-After，否则指数退避并限制最大等待。"""
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                retry_after = retry_after.strip()
                try:
                    delay = float(retry_after)
                    if delay >= 0:
                        return min(delay, MAX_RETRY_DELAY_SECONDS)
                except ValueError:
                    try:
                        retry_at = parsedate_to_datetime(retry_after)
                        if retry_at.tzinfo is not None:
                            delay = (
                                retry_at - datetime.now(timezone.utc)
                            ).total_seconds()
                            if delay >= 0:
                                return min(delay, MAX_RETRY_DELAY_SECONDS)
                    except (TypeError, ValueError, OverflowError):
                        pass

        return min(0.5 * math.pow(2, max(attempt - 1, 0)), MAX_RETRY_DELAY_SECONDS)

    @staticmethod
    def _is_retryable_error(exc: Exception) -> bool:
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in RETRYABLE_STATUS_CODES
        return isinstance(exc, httpx.RequestError)

    async def _sleep_before_retry(
        self,
        attempt: int,
        response: httpx.Response | None = None,
    ) -> None:
        delay = self._retry_delay_seconds(response, attempt)
        if delay > 0:
            await asyncio.sleep(delay)

    def _build_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.8,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        self.ensure_configured()

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        last_error: Exception | None = None
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(1, self.max_attempts + 1):
                response: httpx.Response | None = None
                try:
                    response = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self._build_headers(),
                        json=payload,
                    )
                    response.raise_for_status()
                    data = response.json()

                    content = data["choices"][0]["message"].get("content", "")
                    usage = data.get("usage", {})
                    return content, usage
                except Exception as exc:  # noqa: BLE001 - 需要按类型决定是否重试
                    last_error = exc
                    can_retry = (
                        attempt < self.max_attempts
                        and self._is_retryable_error(exc)
                    )
                    if not can_retry:
                        raise
                    retry_response = (
                        exc.response
                        if isinstance(exc, httpx.HTTPStatusError)
                        else response
                    )
                    await self._sleep_before_retry(attempt, retry_response)

        if last_error is not None:
            raise last_error
        raise RuntimeError("模型请求失败，但未返回具体错误")

    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.85,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        """调用 OpenAI 兼容流式接口，逐段 yield 正文增量。

        仅允许在尚未向调用方输出任何分片前重试建连或首个响应错误；一旦已经
        yield 正文，中途断流不能重新请求，否则会产生重复内容。
        """
        self.ensure_configured()

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        last_error: Exception | None = None

        for attempt in range(1, self.max_attempts + 1):
            emitted = False
            response: httpx.Response | None = None
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    async with client.stream(
                        "POST",
                        f"{self.base_url}/chat/completions",
                        headers=self._build_headers(),
                        json=payload,
                    ) as stream_response:
                        response = stream_response
                        stream_response.raise_for_status()
                        async for line in stream_response.aiter_lines():
                            if not line or not line.startswith("data:"):
                                continue

                            data = line[5:].strip()
                            if data == "[DONE]":
                                break

                            try:
                                chunk = json.loads(data)
                                delta = (
                                    chunk["choices"][0]
                                    .get("delta", {})
                                    .get("content")
                                )
                            except (
                                json.JSONDecodeError,
                                KeyError,
                                IndexError,
                                AttributeError,
                            ):
                                continue

                            if delta:
                                emitted = True
                                yield delta
                return
            except Exception as exc:  # noqa: BLE001 - 输出前按类型重试
                last_error = exc
                can_retry = (
                    not emitted
                    and attempt < self.max_attempts
                    and self._is_retryable_error(exc)
                )
                if not can_retry:
                    raise
                retry_response = (
                    exc.response
                    if isinstance(exc, httpx.HTTPStatusError)
                    else response
                )
                await self._sleep_before_retry(attempt, retry_response)

        if last_error is not None:
            raise last_error


llm_gateway = LLMGateway()
