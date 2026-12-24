from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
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
    model_timeout: int = 120

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
