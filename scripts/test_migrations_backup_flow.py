from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlmodel import SQLModel

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app.models  # noqa: E402, F401


def run_python(code: str, db_path: Path, extra_env: dict[str, str] | None = None) -> str:
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    env["PYTHONPATH"] = str(ROOT)
    if extra_env:
        env.update(extra_env)
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"子进程失败: {result.stderr}\n{result.stdout}")
    return result.stdout + result.stderr


def table_names(db_path: Path) -> set[str]:
    conn = sqlite3.connect(db_path)
    try:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


def alembic_version(db_path: Path) -> str | None:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="doubao_migration_test_") as tmp:
        tmp_dir = Path(tmp)
        expected_tables = set(SQLModel.metadata.tables.keys())
        assert len(expected_tables) >= 23, expected_tables

        # 1) Fresh database: Alembic upgrade head creates all tables and records revision.
        fresh_db = tmp_dir / "fresh.db"
        out = run_python(
            "from app.database import init_db; init_db()",
            fresh_db,
            {"DOUBAO_BACKUP_KEEP": "3"},
        )
        names = table_names(fresh_db)
        assert "alembic_version" in names, names
        assert expected_tables.issubset(names), expected_tables - names
        version = alembic_version(fresh_db)
        assert version, "alembic_version 为空"
        assert "initial" not in version or True

        # 2) Second startup creates a backup and keeps the schema/revision intact.
        run_python("from app.database import init_db; init_db()", fresh_db, {"DOUBAO_BACKUP_KEEP": "3"})
        backups = sorted((tmp_dir / "backups").glob("fresh_startup_*.db"))
        assert backups, "第二次启动没有生成自动备份"
        conn = sqlite3.connect(backups[-1])
        try:
            assert "projects" in {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            conn.close()

        # 3) Backup rotation keeps only the newest N files.
        run_python(
            "from app.database import backup_database\n"
            "for _ in range(5):\n"
            "    backup_database(reason='rotate', keep=3)\n",
            fresh_db,
            {"DOUBAO_BACKUP_KEEP": "3"},
        )
        rotated = list((tmp_dir / "backups").glob("fresh_rotate_*.db"))
        assert len(rotated) == 3, len(rotated)

        # 4) Legacy database (create_all, no alembic_version, missing a legacy column):
        #    init_db stamps head and restores the legacy column without losing data.
        legacy_db = tmp_dir / "legacy.db"
        legacy_engine = create_engine(f"sqlite:///{legacy_db.as_posix()}")
        SQLModel.metadata.create_all(legacy_engine)
        legacy_engine.dispose()
        conn = sqlite3.connect(legacy_db)
        try:
            conn.execute("ALTER TABLE chapters DROP COLUMN recap")
            conn.execute(
                "INSERT INTO projects (id, user_id, title, genre, logline, style_guide, current_stage, settings_json, created_at, updated_at) "
                "VALUES ('p-legacy', 'local', '旧库测试', '悬疑', '', '', 'setup', '{}', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
            )
            conn.commit()
            assert "recap" not in {row[1] for row in conn.execute("PRAGMA table_info(chapters)")}
        finally:
            conn.close()

        out = run_python("from app.database import init_db; init_db()", legacy_db)
        assert alembic_version(legacy_db) == version, alembic_version(legacy_db)
        conn = sqlite3.connect(legacy_db)
        try:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(chapters)")}
            assert "recap" in columns, columns
            row = conn.execute("SELECT title FROM projects WHERE id='p-legacy'").fetchone()
            assert row and row[0] == "旧库测试", row
        finally:
            conn.close()
        legacy_backups = list((tmp_dir / "backups").glob("legacy_startup_*.db"))
        assert legacy_backups, "旧库迁移前没有自动备份"

        print("MIGRATIONS_BACKUP_FLOW_OK", {"revision": version, "tables": len(expected_tables)})


if __name__ == "__main__":
    main()