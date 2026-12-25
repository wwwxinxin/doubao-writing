"""模型设置接口冒烟测试：使用临时 .env，不修改本机真实配置。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
import sys

sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_model_config_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.llm.gateway import llm_gateway  # noqa: E402
from app.main import app  # noqa: E402
from app.services import model_config_service  # noqa: E402


def main() -> None:
    original = {
        "api_key": settings.openai_api_key,
        "base_url": settings.openai_base_url,
        "model": settings.default_model,
        "timeout": settings.model_timeout,
        "gateway_key": llm_gateway.api_key,
        "gateway_base": llm_gateway.base_url,
        "gateway_model": llm_gateway.model,
        "gateway_timeout": llm_gateway.timeout,
    }

    with tempfile.TemporaryDirectory() as temp_dir:
        env_path = Path(temp_dir) / ".env"

        with patch.object(model_config_service, "ENV_PATH", env_path):
            with TestClient(app) as client:
                status = client.get("/api/model/status")
                assert status.status_code == 200, status.text
                assert "env_path" in status.json()

                invalid = client.put(
                    "/api/model/config",
                    json={
                        "base_url": "ftp://example.com/v1",
                        "model": "test-model",
                        "timeout": 60,
                    },
                )
                assert invalid.status_code == 422, invalid.text

                saved = client.put(
                    "/api/model/config",
                    json={
                        "base_url": "https://api.example.com/v1/",
                        "model": "test-model",
                        "timeout": 60,
                        "api_key": "sk-test-secret-123456",
                    },
                )
                assert saved.status_code == 200, saved.text
                saved_data = saved.json()
                assert saved_data["configured"] is True
                assert saved_data["has_api_key"] is True
                assert "sk-test-secret-123456" not in str(saved_data)
                assert saved_data["api_key_masked"].endswith("3456")
                assert llm_gateway.model == "test-model"
                assert llm_gateway.base_url == "https://api.example.com/v1"

                env_text = env_path.read_text(encoding="utf-8")
                assert "OPENAI_API_KEY=" in env_text
                assert "DEFAULT_MODEL=" in env_text
                assert "MODEL_TIMEOUT=" in env_text

                updated = client.put(
                    "/api/model/config",
                    json={
                        "base_url": "https://api.example.com/v1",
                        "model": "test-model-v2",
                        "timeout": 90,
                    },
                )
                assert updated.status_code == 200, updated.text
                assert updated.json()["model"] == "test-model-v2"
                assert "OPENAI_API_KEY=" in env_path.read_text(encoding="utf-8")
                assert llm_gateway.timeout == 90

                async def fake_chat(messages, **kwargs):
                    assert messages[-1]["content"] == "ping"
                    return "pong", {"prompt_tokens": 4, "completion_tokens": 1}

                with patch.object(llm_gateway, "chat", fake_chat):
                    tested = client.post("/api/model/test")
                assert tested.status_code == 200, tested.text
                assert tested.json()["reply"] == "pong"

    settings.openai_api_key = original["api_key"]
    settings.openai_base_url = original["base_url"]
    settings.default_model = original["model"]
    settings.model_timeout = original["timeout"]
    llm_gateway.api_key = original["gateway_key"]
    llm_gateway.base_url = original["gateway_base"]
    llm_gateway.model = original["gateway_model"]
    llm_gateway.timeout = original["gateway_timeout"]

    print("MODEL_CONFIG_FLOW_OK")


if __name__ == "__main__":
    main()
