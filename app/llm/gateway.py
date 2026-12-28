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


class ModelResponseError(RuntimeError):
    """供应商返回了无法按 OpenAI 兼容协议处理的内容。"""


class ModelReasoningExhaustedError(ModelResponseError):
    """推理型模型把全部输出额度用于 reasoning，未产出任何正文。

    这类失败通常是采样随机性导致的（同一提示词重试往往成功），
    网关会放宽 max_tokens 后自动重试一次，而不是直接让上层任务失败。
    """


RETRYABLE_STATUS_CODES = {408, 409, 429, 500, 502, 503, 504}
DEFAULT_MAX_ATTEMPTS = 3
MAX_RETRY_DELAY_SECONDS = 8.0
MAX_PROVIDER_DETAIL_LENGTH = 300
_SEMAPHORES: dict[tuple[int, int], asyncio.Semaphore] = {}
FAST_ROLES = {"draft", "fix", "compress", "recap", "fact"}
STRONG_ROLES = {
    "review",
    "outline",
    "planning",
    "blueprint",
    "inspiration",
    "reverse",
    "submission",
    "search",
}


async def _acquire_generation_slot(limit: int) -> asyncio.Semaphore:
    normalized = max(1, min(8, int(limit or 1)))
    loop = asyncio.get_running_loop()
    key = (id(loop), normalized)
    semaphore = _SEMAPHORES.get(key)
    if semaphore is None:
        semaphore = asyncio.Semaphore(normalized)
        _SEMAPHORES[key] = semaphore
    await semaphore.acquire()
    return semaphore


def _error_message_from_payload(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""

    error = payload.get("error")
    if isinstance(error, dict):
        message = error.get("message") or error.get("code") or error.get("type")
        if message:
            return str(message)
    elif isinstance(error, str) and error.strip():
        return error.strip()

    message = payload.get("message") or payload.get("msg")
    return str(message).strip() if message else ""


def _compact_detail(detail: str) -> str:
    detail = " ".join((detail or "").split())
    if len(detail) > MAX_PROVIDER_DETAIL_LENGTH:
        detail = detail[:MAX_PROVIDER_DETAIL_LENGTH] + "…"
    return detail


def _extract_provider_error(response: httpx.Response | None) -> str:
    if response is None:
        return ""

    try:
        payload = response.json()
    except (json.JSONDecodeError, ValueError):
        payload = None

    detail = _error_message_from_payload(payload)
    if not detail:
        detail = (response.text or "").strip()

    return _compact_detail(detail)


def format_model_error(
    exc: Exception,
    *,
    base_url: str = "",
    model: str = "",
) -> str:
    """把供应商/网络异常转换为可操作的中文提示。"""
    if isinstance(exc, (ModelNotConfiguredError, ModelResponseError)):
        return str(exc)

    if isinstance(exc, httpx.HTTPStatusError):
        response = exc.response
        status_code = response.status_code if response is not None else None
        detail = _extract_provider_error(response)
        detail_text = f"供应商返回：{detail}" if detail else "供应商未返回详细错误"

        if status_code == 400:
            lowered = detail.lower()
            if "model" in lowered or "模型" in detail:
                hint = "请求被拒绝，可能是模型名称错误、模型未开通，或该模型不支持当前参数/JSON 模式"
            else:
                hint = "请求参数被模型接口拒绝，请检查模型名、上下文长度、温度或响应格式等参数"
        elif status_code == 401:
            hint = "API Key 无效、已过期或未携带鉴权信息，请重新填写正确的密钥"
        elif status_code == 403:
            hint = "模型接口拒绝访问，请检查 Key 权限、账户状态、模型开通范围或额度/欠费情况"
        elif status_code == 404:
            hint = (
                "接口地址或模型不存在；请检查 Base URL 是否为兼容接口根地址"
                "（通常以 /v1 结尾），以及模型名称是否正确"
            )
        elif status_code == 408:
            hint = "模型接口请求超时，可稍后重试或在模型设置中增大超时时间"
        elif status_code == 429:
            hint = "触发限流、并发上限或额度限制；请降低并发、稍后重试或检查账户额度"
        elif status_code in {500, 502, 503, 504}:
            hint = "模型供应商服务暂时异常或网关超时，可稍后再试"
        else:
            hint = "模型接口返回错误"

        model_text = f"；当前模型：{model}" if model else ""
        return f"{hint}（HTTP {status_code}）。{detail_text}{model_text}"

    if isinstance(exc, httpx.TimeoutException):
        return (
            "连接模型接口超时；请检查网络、代理或 Base URL，也可在模型设置中增大超时时间。"
            f"当前地址：{base_url or '未配置'}"
        )

    if isinstance(exc, httpx.RequestError):
        return (
            "无法连接模型接口；请检查 Base URL、网络、DNS、代理或防火墙设置，"
            f"当前地址：{base_url or '未配置'}。异常类型：{exc.__class__.__name__}"
        )

    return str(exc) or exc.__class__.__name__


def _annotate_model_error(exc: Exception, gateway: "LLMGateway") -> Exception:
    if isinstance(exc, (httpx.HTTPStatusError, httpx.RequestError)):
        message = format_model_error(
            exc,
            base_url=gateway.base_url,
            model=gateway.model,
        )
        try:
            exc.args = (message,)
        except Exception:  # noqa: BLE001 - 异常参数不可写时保留原异常即可
            pass
        try:
            setattr(exc, "user_message", message)
        except Exception:  # noqa: BLE001
            pass
    return exc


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

    def resolve_model_name(self, role: str | None = None, *, escalate: bool = False) -> str:
        """按任务角色选择模型：正文走快速模型、审稿走强模型，失败时才升级。"""
        role_key = (role or "").strip().lower()
        escalation = (settings.escalation_model or "").strip()
        fast = (settings.fast_model or "").strip()
        strong = (settings.strong_model or "").strip()
        if escalate and escalation:
            return escalation
        if role_key in FAST_ROLES and fast:
            return fast
        if role_key in STRONG_ROLES and strong:
            return strong
        return (self.model or settings.default_model or "").strip()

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

    def _reasoning_effort(self, model: str | None = None) -> str:
        """返回本次请求应发送的 reasoning_effort（未配置且非已知思考模型时为空）。

        MiniMax M3 系列强制开启自适应思考且拒绝 `none`，默认力度会把大量 token 花在
        思考上（实测 L1 提纲单次可消耗 4000+ 推理 token，直接把 max_tokens 吃满），
        因此对 M3 系列默认使用 minimal，并允许用 MODEL_REASONING_EFFORT 覆盖。
        """
        explicit = (settings.model_reasoning_effort or "").strip()
        if explicit:
            return explicit
        model_l = (model or self.model or "").lower()
        base_l = (self.base_url or "").lower()
        if ("minimax" in base_l or "minimax" in model_l) and "m3" in model_l:
            return "minimal"
        return ""

    def _runtime_limits(
        self, max_tokens: int | None, model: str | None = None
    ) -> tuple[int | None, float, int]:
        """读取统一生成参数：输出上限、超时与并发；读取失败时回退原有配置。"""
        timeout = float(self.timeout)
        concurrency = 1
        try:
            from app.services.generation_settings_service import (
                get_effective_generation_config,
            )

            config = get_effective_generation_config(
                base_url=self.base_url, model=model or self.model
            )
            cap = config.get("max_output_tokens")
            if cap:
                cap_int = int(cap)
                if cap_int > 0:
                    if max_tokens is None:
                        max_tokens = cap_int
                    else:
                        max_tokens = min(int(max_tokens), cap_int)
            configured_timeout = config.get("timeout_seconds")
            if configured_timeout:
                timeout = float(configured_timeout)
            concurrency = max(1, min(8, int(config.get("concurrency") or 1)))
        except Exception:  # noqa: BLE001 - 参数读取异常不能阻断模型调用
            pass
        return max_tokens, timeout, concurrency

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.8,
        max_tokens: int | None = None,
        json_mode: bool = False,
        role: str | None = None,
        escalate: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        effective_model = self.resolve_model_name(role, escalate=escalate)
        effective_tokens, effective_timeout, concurrency = self._runtime_limits(
            max_tokens, model=effective_model
        )
        semaphore = await _acquire_generation_slot(concurrency)
        try:
            content, usage = await self._chat_impl(
                messages,
                temperature=temperature,
                max_tokens=effective_tokens,
                json_mode=json_mode,
                timeout=effective_timeout,
                model=effective_model,
            )
            usage = dict(usage)
            usage["_model"] = effective_model
            usage["_role"] = role or ""
            usage["_escalated"] = bool(escalate and effective_model != self.resolve_model_name(role))
            return content, usage
        finally:
            semaphore.release()

    async def _chat_impl(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        max_tokens: int | None,
        json_mode: bool,
        timeout: float,
        model: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        self.ensure_configured()
        effective_model = model or self.model

        payload: dict[str, Any] = {
            "model": effective_model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        reasoning_effort = self._reasoning_effort(effective_model)
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort

        last_error: Exception | None = None
        reasoning_retried = False
        async with httpx.AsyncClient(timeout=timeout) as client:
            for attempt in range(1, self.max_attempts + 1):
                response: httpx.Response | None = None
                try:
                    response = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self._build_headers(),
                        json=payload,
                    )
                    response.raise_for_status()
                    try:
                        data = response.json()
                    except (json.JSONDecodeError, ValueError) as exc:
                        raise ModelResponseError(
                            "模型接口返回了无法解析的 JSON，请检查 Base URL 是否指向兼容的聊天接口。"
                        ) from exc

                    provider_error = _error_message_from_payload(data)
                    if provider_error:
                        raise ModelResponseError(
                            f"模型接口返回错误：{_compact_detail(provider_error)}"
                        )

                    try:
                        choice = data["choices"][0]
                        message = choice.get("message") or {}
                        content = message.get("content")
                    except (KeyError, IndexError, TypeError, AttributeError) as exc:
                        raise ModelResponseError(
                            "模型响应缺少 choices[0].message.content，可能是接口协议不兼容、"
                            "返回了任务状态结构，或模型仅返回推理字段。"
                        ) from exc

                    if content is None or not str(content).strip():
                        finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
                        reasoning = message.get("reasoning_content") or message.get("reasoning")
                        has_reasoning = isinstance(reasoning, str) and bool(reasoning.strip())
                        if finish_reason == "content_filter":
                            raise ModelResponseError(
                                "模型未返回正文，内容可能被供应商安全策略拦截（content_filter）。"
                            )
                        if finish_reason == "length":
                            if has_reasoning:
                                raise ModelReasoningExhaustedError(
                                    "模型把输出额度用在了推理内容上，没有产出正文（finish_reason=length）。"
                                    "该模型属于推理型模型，请增大 max_tokens（例如 4000 以上）或缩短输入。"
                                )
                            raise ModelReasoningExhaustedError(
                                "模型输出在产生正文前达到长度上限（finish_reason=length），请增大 max_tokens 或缩短输入。"
                            )
                        if has_reasoning:
                            raise ModelResponseError(
                                "模型只返回了推理内容（reasoning_content），没有返回正文。"
                                "请确认模型支持普通聊天输出，或关闭思考模式后重试。"
                            )
                        raise ModelResponseError("模型返回了空正文，请更换模型、调整提示词或稍后重试。")

                    usage_raw = data.get("usage", {}) if isinstance(data, dict) else {}
                    usage = dict(usage_raw) if isinstance(usage_raw, dict) else {}
                    finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
                    if finish_reason:
                        usage["finish_reason"] = finish_reason
                    return str(content), usage
                except Exception as exc:  # noqa: BLE001 - 需要按类型决定是否重试
                    last_error = exc
                    if (
                        isinstance(exc, ModelReasoningExhaustedError)
                        and not reasoning_retried
                        and attempt < self.max_attempts
                    ):
                        # 推理型模型偶发把全部额度用于思考：同一提示词重试往往成功。
                        # 先尝试把 max_tokens 提到配置允许的上限，再重试一次。
                        reasoning_retried = True
                        cap = payload.get("max_tokens")
                        try:
                            cap_tokens, _, _ = self._runtime_limits(None, model=effective_model)
                            if cap_tokens:
                                cap = max(int(cap or 0), int(cap_tokens))
                        except Exception:  # noqa: BLE001
                            pass
                        if cap:
                            payload["max_tokens"] = int(cap)
                        continue
                    can_retry = (
                        attempt < self.max_attempts
                        and self._is_retryable_error(exc)
                    )
                    if not can_retry:
                        raise _annotate_model_error(exc, self)
                    retry_response = (
                        exc.response
                        if isinstance(exc, httpx.HTTPStatusError)
                        else response
                    )
                    await self._sleep_before_retry(attempt, retry_response)

        if last_error is not None:
            raise _annotate_model_error(last_error, self)
        raise RuntimeError("模型请求失败，但未返回具体错误")

    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.85,
        max_tokens: int | None = None,
        role: str | None = None,
        escalate: bool = False,
    ) -> AsyncIterator[str]:
        effective_model = self.resolve_model_name(role, escalate=escalate)
        effective_tokens, effective_timeout, concurrency = self._runtime_limits(
            max_tokens, model=effective_model
        )
        semaphore = await _acquire_generation_slot(concurrency)
        try:
            async for chunk in self._chat_stream_impl(
                messages,
                temperature=temperature,
                max_tokens=effective_tokens,
                timeout=effective_timeout,
                model=effective_model,
            ):
                yield chunk
        finally:
            semaphore.release()

    async def _chat_stream_impl(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        max_tokens: int | None,
        timeout: float,
        model: str | None = None,
    ) -> AsyncIterator[str]:
        """调用 OpenAI 兼容流式接口，逐段 yield 正文增量。

        仅允许在尚未向调用方输出任何分片前重试建连或首个响应错误；一旦已经
        yield 正文，中途断流不能重新请求，否则会产生重复内容。
        """
        self.ensure_configured()
        effective_model = model or self.model

        payload: dict[str, Any] = {
            "model": effective_model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        reasoning_effort = self._reasoning_effort(effective_model)
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort

        last_error: Exception | None = None

        for attempt in range(1, self.max_attempts + 1):
            emitted = False
            stream_finish_reason: str | None = None
            response: httpx.Response | None = None
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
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
                            except (json.JSONDecodeError, ValueError):
                                continue

                            provider_error = _error_message_from_payload(chunk)
                            if provider_error:
                                raise ModelResponseError(
                                    "模型流式响应返回错误："
                                    f"{_compact_detail(provider_error)}"
                                )

                            choices = chunk.get("choices") if isinstance(chunk, dict) else None
                            if not choices:
                                continue

                            choice = choices[0]
                            delta = (choice.get("delta") or {}).get("content")
                            finish_reason = choice.get("finish_reason")

                            if finish_reason:
                                stream_finish_reason = finish_reason

                            if delta:
                                emitted = True
                                yield delta
                            elif not emitted and finish_reason == "content_filter":
                                raise ModelResponseError(
                                    "模型未返回正文，内容可能被供应商安全策略拦截（content_filter）。"
                                )
                            elif not emitted and finish_reason == "length":
                                raise ModelResponseError(
                                    "模型输出在产生正文前达到长度上限（finish_reason=length），请增大 max_tokens 或缩短输入。"
                                )
                if not emitted:
                    raise ModelResponseError("模型流式响应结束但没有返回正文，请检查模型名、提示词或供应商兼容性。")
                if stream_finish_reason == "length":
                    raise ModelResponseError(
                        "模型输出达到长度上限（finish_reason=length），正文可能不完整；"
                        "请缩短单章目标字数、调大 max_tokens 后重试，或从检查点续写。"
                    )
                return
            except Exception as exc:  # noqa: BLE001 - 输出前按类型重试
                last_error = exc
                can_retry = (
                    not emitted
                    and attempt < self.max_attempts
                    and self._is_retryable_error(exc)
                )
                if not can_retry:
                    raise _annotate_model_error(exc, self)
                retry_response = (
                    exc.response
                    if isinstance(exc, httpx.HTTPStatusError)
                    else response
                )
                await self._sleep_before_retry(attempt, retry_response)

        if last_error is not None:
            raise _annotate_model_error(last_error, self)


llm_gateway = LLMGateway()
