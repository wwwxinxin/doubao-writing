from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.llm import gateway as gateway_module
from app.llm.gateway import (
    LLMGateway,
    ModelResponseError,
    format_model_error,
)


SSE_CHUNK = (
    'data: {"choices":[{"delta":{"content":"恢复正文"}}]}\n\n'
    "data: [DONE]\n\n"
)


class FailingThenSuccessTransport(httpx.AsyncBaseTransport):
    def __init__(self, status_code: int = 429) -> None:
        self.status_code = status_code
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.calls == 1:
            return httpx.Response(
                self.status_code,
                headers={"Retry-After": "0"},
                json={"error": {"message": "临时限流"}},
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "调用成功"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 2},
            },
        )


class StreamRetryTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.calls == 1:
            return httpx.Response(
                503,
                headers={"Retry-After": "0"},
                json={"error": {"message": "服务暂时不可用"}},
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=SSE_CHUNK.encode("utf-8"),
        )


class BadRequestTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return httpx.Response(400, json={"error": {"message": "参数错误"}})


class RetryExhaustedTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return httpx.Response(503, headers={"Retry-After": "0"})


class InvalidChoiceTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return httpx.Response(200, json={"ok": True, "data": {}})


class StreamErrorEventTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        body = (
            'data: {"error":{"message":"内容被安全策略拦截","type":"content_filter"}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=body.encode("utf-8"),
        )


class MidStreamDisconnect(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield (
            'data: {"choices":[{"delta":{"content":"已有片段"}}]}\n\n'
        ).encode("utf-8")
        raise httpx.ReadError("模拟流式连接中断")


class MidStreamFailureTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=MidStreamDisconnect(),
        )


def make_client_class(transport: httpx.AsyncBaseTransport):
    class MockAsyncClient(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    return MockAsyncClient


async def main_async() -> None:
    gateway = LLMGateway(
        api_key="test-key",
        base_url="http://model.test/v1",
        model="test-model",
        timeout=5,
        max_attempts=3,
    )
    messages = [{"role": "user", "content": "测试"}]
    sleep_calls: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)

    # 非流式：429 后重试成功。
    transport = FailingThenSuccessTransport(429)
    with patch.object(
        gateway_module.httpx, "AsyncClient", make_client_class(transport)
    ), patch.object(gateway_module.asyncio, "sleep", fake_sleep):
        content, usage = await gateway.chat(messages)
    assert content == "调用成功"
    assert usage["completion_tokens"] == 2
    assert transport.calls == 2
    assert sleep_calls == []

    retry_response = httpx.Response(429, headers={"Retry-After": "3"})
    assert gateway._retry_delay_seconds(retry_response, 1) == 3
    assert gateway._retry_delay_seconds(None, 1) == 0.5
    assert gateway._retry_delay_seconds(None, 4) == 4

    # 非流式：400 属于请求错误，不重试。
    bad_transport = BadRequestTransport()
    sleep_calls.clear()
    with patch.object(
        gateway_module.httpx, "AsyncClient", make_client_class(bad_transport)
    ), patch.object(gateway_module.asyncio, "sleep", fake_sleep):
        try:
            await gateway.chat(messages)
        except httpx.HTTPStatusError as exc:
            assert exc.response.status_code == 400
            assert "请求参数" in str(exc)
            assert "参数错误" in str(exc)
        else:
            raise AssertionError("400 响应应当抛出 HTTPStatusError")
    assert bad_transport.calls == 1
    assert sleep_calls == []

    # 非流式：503 达到最大尝试次数后抛出。
    exhausted_transport = RetryExhaustedTransport()
    with patch.object(
        gateway_module.httpx, "AsyncClient", make_client_class(exhausted_transport)
    ), patch.object(gateway_module.asyncio, "sleep", fake_sleep):
        try:
            await gateway.chat(messages)
        except httpx.HTTPStatusError as exc:
            assert exc.response.status_code == 503
        else:
            raise AssertionError("持续 503 应当在重试耗尽后抛出")
    assert exhausted_transport.calls == 3

    # 非流式：200 但响应结构不符合协议时给出明确错误，且不重试。
    invalid_choice_transport = InvalidChoiceTransport()
    with patch.object(
        gateway_module.httpx,
        "AsyncClient",
        make_client_class(invalid_choice_transport),
    ), patch.object(gateway_module.asyncio, "sleep", fake_sleep):
        try:
            await gateway.chat(messages)
        except ModelResponseError as exc:
            assert "choices" in str(exc)
        else:
            raise AssertionError("缺少 choices 的响应应当抛出 ModelResponseError")
    assert invalid_choice_transport.calls == 1

    # 流式：HTTP 200 的 SSE error 帧应作为协议错误抛出，而不是空正文。
    stream_error_transport = StreamErrorEventTransport()
    with patch.object(
        gateway_module.httpx,
        "AsyncClient",
        make_client_class(stream_error_transport),
    ), patch.object(gateway_module.asyncio, "sleep", fake_sleep):
        try:
            async for _ in gateway.chat_stream(messages):
                pass
        except ModelResponseError as exc:
            assert "内容被安全策略拦截" in str(exc)
        else:
            raise AssertionError("SSE error 帧应当抛出 ModelResponseError")
    assert stream_error_transport.calls == 1

    # 流式：建连阶段 503 可重试，第二次正常输出。
    stream_transport = StreamRetryTransport()
    with patch.object(
        gateway_module.httpx, "AsyncClient", make_client_class(stream_transport)
    ), patch.object(gateway_module.asyncio, "sleep", fake_sleep):
        chunks = [chunk async for chunk in gateway.chat_stream(messages)]
    assert "".join(chunks) == "恢复正文"
    assert stream_transport.calls == 2

    # 流式：已经输出片段后断连不能重新请求，避免重复正文。
    mid_stream_transport = MidStreamFailureTransport()
    with patch.object(
        gateway_module.httpx,
        "AsyncClient",
        make_client_class(mid_stream_transport),
    ), patch.object(gateway_module.asyncio, "sleep", fake_sleep):
        emitted: list[str] = []
        try:
            async for chunk in gateway.chat_stream(messages):
                emitted.append(chunk)
        except httpx.ReadError:
            pass
        else:
            raise AssertionError("流式读取中途断连应当向上抛出")
    assert emitted == ["已有片段"]
    assert mid_stream_transport.calls == 1

    # 错误格式化：鉴权、地址/模型不存在和连接超时应给出可操作提示。
    request = httpx.Request("POST", "http://model.test/v1/chat/completions")
    auth_response = httpx.Response(
        401,
        request=request,
        json={"error": {"message": "Invalid API key"}},
    )
    auth_message = format_model_error(
        httpx.HTTPStatusError("raw", request=request, response=auth_response),
        base_url="http://model.test/v1",
        model="test-model",
    )
    assert "API Key" in auth_message
    assert "Invalid API key" in auth_message

    not_found_response = httpx.Response(
        404,
        request=request,
        json={"error": {"message": "model not found"}},
    )
    not_found_message = format_model_error(
        httpx.HTTPStatusError("raw", request=request, response=not_found_response),
        base_url="http://model.test/v1",
        model="missing-model",
    )
    assert "Base URL" in not_found_message
    assert "missing-model" in not_found_message

    timeout_message = format_model_error(
        httpx.ConnectTimeout("connect timed out", request=request),
        base_url="http://model.test/v1",
    )
    assert "超时" in timeout_message
    assert "http://model.test/v1" in timeout_message


def main() -> None:
    asyncio.run(main_async())
    print("LLM_RETRY_OK")


if __name__ == "__main__":
    main()
