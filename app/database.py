from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import inspect, text
from sqlmodel import Session, SQLModel, create_engine

from app.config import settings

connect_args: dict[str, object] = {}
if settings.database_url.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_engine(
    settings.database_url,
    echo=False,
    connect_args=connect_args,
)


def init_db() -> None:
    """创建所有数据表。

    当前阶段使用 SQLModel.metadata.create_all；
    引入 Alembic 后改为数据库迁移。
    """
    import app.models  # noqa: F401

    SQLModel.metadata.create_all(engine)
    _ensure_legacy_columns()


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
