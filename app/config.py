from __future__ import annotations

import os
import sys
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _resolve_app_home() -> Path:
    override = os.environ.get("DOUBAO_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        # PyInstaller 打包后，可写数据库和 .env 放在 exe 同级目录，
        # 不能放在临时解压目录 sys._MEIPASS。
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_HOME = _resolve_app_home()
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_HOME))
DATA_DIR = APP_HOME / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_DB_PATH = (DATA_DIR / "doubao_writing.db").as_posix()


class Settings(BaseSettings):
    app_name: str = "豆包写作"
    host: str = "127.0.0.1"
    port: int = 8765
    database_url: str = f"sqlite:///{DEFAULT_DB_PATH}"

    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    default_model: str = ""
    # 可选路由模型：留空时全部回退到 default_model，保持旧配置完全兼容。
    fast_model: str = ""
    strong_model: str = ""
    escalation_model: str = ""
    model_timeout: int = 120
    # 思考型模型的推理力度（如 minimal / low / medium / high）。
    # 留空时：MiniMax M3 系列自动使用 minimal，避免思考 token 占满输出额度；其他模型不发送该参数。
    model_reasoning_effort: str = ""

    model_config = SettingsConfigDict(
        env_file=APP_HOME / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
