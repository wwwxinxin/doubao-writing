from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import patch

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.llm import gateway as gateway_module
from app.llm.gateway import LLMGateway, ModelReasoningExhaustedError


class ReasoningExhaustedTransport(httpx.AsyncBaseTransport):
    def __init__(self, fail_times: int) -> None:
        self.fail_times = fail_times
        self.calls = 0
        self.payloads: list[dict] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        self.payloads.append(json.loads(request.content.decode("utf-8")))
        if self.calls <= self.fail_times:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": "",
                                "reasoning_content": "反复思考但没有给出结论" * 50,
                            },
                            "finish_reason": "length",
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 9000},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": '{"score": 88, "issues": []}'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 40},
            },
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
        model="MiniMax-M3.1-Flash",
        timeout=5,
        max_attempts=3,
    )
    messages = [{"role": "user", "content": "审稿"}]
    fake_config = {"max_output_tokens": 12000, "timeout_seconds": 30, "concurrency": 1}

    with patch(
        "app.services.generation_settings_service.get_effective_generation_config",
        return_value=fake_config,
    ), patch.object(gateway_module.asyncio, "sleep", side_effect=AssertionError("不应退避等待")):
        # 第一次推理耗尽，第二次成功：应自动放宽 max_tokens 重试一次。
        transport = ReasoningExhaustedTransport(fail_times=1)
        with patch.object(gateway_module.httpx, "AsyncClient", make_client_class(transport)):
            content, usage = await gateway.chat(messages, max_tokens=9000, json_mode=True)
        assert content.startswith('{"score"'), content
        assert transport.calls == 2, transport.calls
        assert transport.payloads[0]["max_tokens"] == 9000
        assert transport.payloads[1]["max_tokens"] == 12000
        assert transport.payloads[0]["reasoning_effort"] == "minimal"
        assert transport.payloads[1]["reasoning_effort"] == "minimal"
        assert usage.get("completion_tokens") == 40

        # 连续两次推理耗尽：只额外重试一次，不无限循环。
        always_fail = ReasoningExhaustedTransport(fail_times=10)
        with patch.object(gateway_module.httpx, "AsyncClient", make_client_class(always_fail)):
            try:
                await gateway.chat(messages, max_tokens=12000, json_mode=True)
            except ModelReasoningExhaustedError as exc:
                assert "推理" in str(exc)
            else:
                raise AssertionError("持续推理耗尽应抛出 ModelReasoningExhaustedError")
        assert always_fail.calls == 2, always_fail.calls
        assert [p["max_tokens"] for p in always_fail.payloads] == [12000, 12000]

    # 无 JSON 审稿调用：同样受益于重试。
    with patch(
        "app.services.generation_settings_service.get_effective_generation_config",
        return_value=fake_config,
    ):
        transport = ReasoningExhaustedTransport(fail_times=1)
        with patch.object(gateway_module.httpx, "AsyncClient", make_client_class(transport)):
            content, _ = await gateway.chat(messages, max_tokens=9000)
        assert transport.calls == 2
        assert [p["max_tokens"] for p in transport.payloads] == [9000, 12000]
        assert "response_format" not in transport.payloads[1]

    print("REASONING_RETRY_OK")


if __name__ == "__main__":
    asyncio.run(main_async())
