from __future__ import annotations

import os
import sqlite3
from collections.abc import Generator
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from sqlmodel import Session, SQLModel, create_engine

from app.config import APP_HOME, RESOURCE_DIR, settings

connect_args: dict[str, object] = {}
if settings.database_url.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_engine(
    settings.database_url,
    echo=False,
    connect_args=connect_args,
)

DEFAULT_BACKUP_KEEP = 10


def init_db() -> None:
    """启动数据库：先自动备份，再执行 Alembic 迁移。"""
    import app.models  # noqa: F401

    backup_file = backup_database(reason="startup")
    if backup_file is not None:
        print(f"[数据库] 已自动备份：{backup_file}")
    _run_migrations()


def _sqlite_db_path() -> Path | None:
    try:
        url = make_url(settings.database_url)
    except Exception:
        return None
    if url.get_backend_name() != "sqlite":
        return None
    database = url.database
    if not database or database == ":memory:":
        return None
    path = Path(database)
    if not path.is_absolute():
        path = (APP_HOME / path).resolve()
    return path


def _backup_keep_count() -> int:
    raw = os.environ.get("DOUBAO_BACKUP_KEEP", str(DEFAULT_BACKUP_KEEP))
    try:
        return max(1, min(100, int(raw)))
    except (TypeError, ValueError):
        return DEFAULT_BACKUP_KEEP


def backup_database(reason: str = "startup", keep: int | None = None) -> Path | None:
    """使用 SQLite 在线备份 API 复制当前数据库，并轮转保留最近若干份。

    仅处理文件型 SQLite 数据库；内存库、空库或非 SQLite 数据库返回 None。
    备份失败不会阻止应用启动。
    """
    db_path = _sqlite_db_path()
    if db_path is None or not db_path.exists():
        return None
    try:
        if db_path.stat().st_size == 0:
            return None
    except OSError:
        return None

    backup_dir = db_path.parent / "backups"
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = backup_dir / f"{db_path.stem}_{reason}_{stamp}.db"
    if target.exists():
        target = backup_dir / f"{db_path.stem}_{reason}_{stamp}_{datetime.now().microsecond:06d}.db"

    source_conn = None
    target_conn = None
    try:
        source_conn = sqlite3.connect(str(db_path), timeout=10)
        target_conn = sqlite3.connect(str(target), timeout=10)
        with target_conn:
            source_conn.backup(target_conn)
    except Exception as exc:
        print(f"[数据库] 自动备份失败（继续启动）：{exc}")
        try:
            if target.exists():
                target.unlink()
        except OSError:
            pass
        return None
    finally:
        if target_conn is not None:
            target_conn.close()
        if source_conn is not None:
            source_conn.close()

    keep_count = _backup_keep_count() if keep is None else max(1, keep)
    try:
        backups = sorted(
            backup_dir.glob(f"{db_path.stem}_*.db"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for old in backups[keep_count:]:
            try:
                old.unlink()
            except OSError:
                pass
    except OSError:
        pass
    return target


def _alembic_config() -> Config:
    ini_path = RESOURCE_DIR / "alembic.ini"
    script_dir = RESOURCE_DIR / "alembic"
    config = Config(str(ini_path)) if ini_path.exists() else Config()
    config.set_main_option("script_location", str(script_dir))
    config.attributes["configure_logger"] = False
    return config


def _run_migrations() -> None:
    """执行 Alembic 迁移。

    - 全新数据库：从空库执行 upgrade head 建全部表；
    - 已有旧版数据库且没有 alembic_version：补齐旧列后 stamp head，保留原数据；
    - 已接入 Alembic 的数据库：执行 upgrade head 升级到最新版本。
    """
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    has_version_table = "alembic_version" in table_names
    app_tables = table_names - {"alembic_version"}

    config = _alembic_config()
    if app_tables and not has_version_table:
        # 兼容引入 Alembic 之前由 create_all 创建的本地数据库。
        SQLModel.metadata.create_all(engine)
        _ensure_legacy_columns()
        command.stamp(config, "head")
        return

    command.upgrade(config, "head")


def _ensure_legacy_columns() -> None:
    """为尚无 Alembic 的本地 SQLite 开发库补齐新增列。"""
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())

    with engine.begin() as connection:
        if "projects" in table_names:
            project_columns = {
                column["name"] for column in inspector.get_columns("projects")
            }
            if "chapter_target_words" not in project_columns:
                connection.execute(
                    text("ALTER TABLE projects ADD COLUMN chapter_target_words INTEGER")
                )

        if "chapters" in table_names:
            chapter_columns = {
                column["name"] for column in inspector.get_columns("chapters")
            }
            if "recap" not in chapter_columns:
                connection.execute(text("ALTER TABLE chapters ADD COLUMN recap TEXT"))
            if "volume_id" not in chapter_columns:
                connection.execute(text("ALTER TABLE chapters ADD COLUMN volume_id TEXT"))
            if "target_words" not in chapter_columns:
                connection.execute(text("ALTER TABLE chapters ADD COLUMN target_words INTEGER"))

        if "jobs" in table_names:
            job_columns = {column["name"] for column in inspector.get_columns("jobs")}
            if "checkpoint_json" not in job_columns:
                connection.execute(
                    text("ALTER TABLE jobs ADD COLUMN checkpoint_json TEXT DEFAULT '{}'")
                )

        if "reverse_analysis_reports" in table_names:
            report_columns = {
                column["name"]
                for column in inspector.get_columns("reverse_analysis_reports")
            }
            if "title" not in report_columns:
                connection.execute(
                    text("ALTER TABLE reverse_analysis_reports ADD COLUMN title TEXT")
                )


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session