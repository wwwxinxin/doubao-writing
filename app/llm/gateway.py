from __future__ import annotations

from typing import Any

import httpx

from app.config import settings


class ModelNotConfiguredError(RuntimeError):
    pass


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
    ) -> None:
        self.api_key = api_key if api_key is not None else settings.openai_api_key
        self.base_url = (base_url or settings.openai_base_url).rstrip("/")
        self.model = model or settings.default_model
        self.timeout = timeout or settings.model_timeout

    def ensure_configured(self) -> None:
        if not self.api_key:
            raise ModelNotConfiguredError("未配置 OPENAI_API_KEY")
        if not self.model:
            raise ModelNotConfiguredError("未配置 DEFAULT_MODEL")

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

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        content = data["choices"][0]["message"].get("content", "")
        usage = data.get("usage", {})
        return content, usage


llm_gateway = LLMGateway()
