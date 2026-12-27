"""项目总览台 + 结构管理（分卷/字数）冒烟测试。"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_structure_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

# 先造一个旧版 SQLite 库：projects 没有 chapter_target_words，chapters 没有 volume_id / target_words。
conn = sqlite3.connect(_DB)
conn.executescript(
    """
    CREATE TABLE projects (
        id TEXT PRIMARY KEY,
        user_id TEXT,
        title TEXT,
        genre TEXT,
        sub_genre TEXT,
        logline TEXT,
        style_guide TEXT,
        target_words INTEGER,
        current_stage TEXT,
        settings_json TEXT,
        created_at DATETIME,
        updated_at DATETIME
    );
    CREATE TABLE chapters (
        id TEXT PRIMARY KEY,
        project_id TEXT,
        chapter_no INTEGER,
        title TEXT,
        status TEXT,
        word_count INTEGER,
        summary TEXT,
        recap TEXT,
        current_version_id TEXT,
        blueprint_json TEXT,
        blueprint_status TEXT,
        locked BOOLEAN,
        created_at DATETIME,
        updated_at DATETIME
    );
    """
)
conn.execute(
    "INSERT INTO projects VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
    (
        "legacy-project",
        "local",
        "旧库长篇",
        "悬疑",
        None,
        "灯塔与失踪的姐姐",
        None,
        300000,
        "setup",
        "{}",
        "2026-01-01 00:00:00",
        "2026-01-01 00:00:00",
    ),
)
conn.execute(
    "INSERT INTO chapters VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
    (
        "legacy-ch-1",
        "legacy-project",
        1,
        "第一章 旧信",
        "draft_ready",
        1200,
        "旧摘要",
        "旧回顾",
        None,
        "{}",
        "approved",
        0,
        "2026-01-01 00:00:00",
        "2026-01-01 00:00:00",
    ),
)
conn.execute(
    "INSERT INTO chapters VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
    (
        "legacy-ch-2",
        "legacy-project",
        2,
        "第二章 空船",
        "planned",
        0,
        None,
        None,
        None,
        "{}",
        "draft",
        0,
        "2026-01-01 00:00:00",
        "2026-01-01 00:00:00",
    ),
)
conn.commit()
conn.close()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def main() -> None:
    with TestClient(app) as client:
        pid = "legacy-project"
        # 旧库自动补列后正常读取
        overview = client.get(f"/api/projects/{pid}/overview")
        assert overview.status_code == 200, overview.text
        data = overview.json()
        assert data["project"]["title"] == "旧库长篇"
        assert data["stats"]["chapter_count"] == 2, data["stats"]
        assert data["stats"]["total_words"] == 1200, data["stats"]
        assert data["stats"]["target_words"] == 300000, data["stats"]
        assert data["stats"]["chapter_target_words"] is None
        assert data["stats"]["progress_percent"] == 0.4, data["stats"]
        assert data["volumes"] == []
        assert data["unassigned"]["chapter_count"] == 2
        assert data["unassigned"]["word_count"] == 1200
        assert data["next_chapter"]["chapter_no"] == 2
        assert data["next_chapter"]["stage"] == "blueprint_review"
        keys = {todo["key"] for todo in data["todos"]}
        assert {"foreshadows", "facts", "review_failed", "blueprint_review", "unwritten"} <= keys

        # 字数设置：全书目标 + 默认单章目标
        updated = client.patch(
            f"/api/projects/{pid}",
            json={"target_words": 400000, "chapter_target_words": 2500},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["chapter_target_words"] == 2500

        # 新建分卷
        v1 = client.post(
            f"/api/projects/{pid}/volumes",
            json={"title": "第一卷 雾起", "summary": "灯塔与旧信", "target_words": 100000},
        )
        assert v1.status_code == 201, v1.text
        v1 = v1.json()
        assert v1["order_index"] == 0
        v2 = client.post(
            f"/api/projects/{pid}/volumes",
            json={"title": "第二卷 潮落", "target_words": 200000},
        )
        assert v2.status_code == 201, v2.text
        v2 = v2.json()
        assert v2["order_index"] == 1

        # 空标题分卷被拒绝
        bad_volume = client.post(f"/api/projects/{pid}/volumes", json={"title": "  "})
        assert bad_volume.status_code == 422, bad_volume.text

        # 章节归属分卷 + 单章目标字数
        ch1 = client.patch(
            "/api/chapters/legacy-ch-1",
            json={"volume_id": v1["id"], "target_words": 3000},
        )
        assert ch1.status_code == 200, ch1.text
        assert ch1.json()["volume_id"] == v1["id"]
        assert ch1.json()["target_words"] == 3000
        ch2 = client.patch(
            "/api/chapters/legacy-ch-2",
            json={"volume_id": v2["id"], "target_words": 2000},
        )
        assert ch2.status_code == 200, ch2.text

        # 不能挂到别的项目的分卷
        invalid = client.patch(
            "/api/chapters/legacy-ch-2",
            json={"volume_id": "not-exist"},
        )
        assert invalid.status_code == 400, invalid.text

        # 新增章节直接归入分卷
        ch3 = client.post(
            f"/api/chapters/project/{pid}",
            json={"title": "第三章 回声", "volume_id": v2["id"], "target_words": 1800},
        )
        assert ch3.status_code == 201, ch3.text
        ch3 = ch3.json()
        assert ch3["chapter_no"] == 3
        assert ch3["volume_id"] == v2["id"]

        overview = client.get(f"/api/projects/{pid}/overview").json()
        assert overview["stats"]["volume_count"] == 2
        assert overview["stats"]["chapter_count"] == 3
        assert overview["stats"]["target_words"] == 400000
        assert overview["stats"]["chapter_target_words"] == 2500
        vol_map = {item["id"]: item for item in overview["volumes"]}
        assert vol_map[v1["id"]]["chapter_count"] == 1
        assert vol_map[v1["id"]]["word_count"] == 1200
        assert vol_map[v1["id"]]["progress_percent"] == 1.2
        assert vol_map[v2["id"]]["chapter_count"] == 2
        chapter_map = {item["chapter_no"]: item for item in overview["chapters"]}
        assert chapter_map[1]["stage"] == "drafted"
        assert chapter_map[1]["target_words"] == 3000
        assert chapter_map[2]["stage"] == "blueprint_review"
        assert chapter_map[2]["target_words"] == 2000
        assert overview["unassigned"]["chapter_count"] == 0

        # 同分卷内章节下移 / 上移
        moved = client.post("/api/chapters/legacy-ch-2/move", json={"direction": "down"})
        assert moved.status_code == 200, moved.text
        ordered = moved.json()
        by_title = {item["title"]: item["chapter_no"] for item in ordered}
        assert by_title["第二章 空船"] == 3
        assert by_title["第三章 回声"] == 2
        moved_back = client.post("/api/chapters/legacy-ch-2/move", json={"direction": "up"})
        assert moved_back.status_code == 200, moved_back.text
        by_title = {item["title"]: item["chapter_no"] for item in moved_back.json()}
        assert by_title["第二章 空船"] == 2
        assert by_title["第三章 回声"] == 3
        boundary = client.post("/api/chapters/legacy-ch-1/move", json={"direction": "up"})
        assert boundary.status_code == 400, boundary.text

        # 分卷上移 / 下移
        vmoved = client.post(f"/api/volumes/{v2['id']}/move?direction=up")
        assert vmoved.status_code == 200, vmoved.text
        assert [item["title"] for item in vmoved.json()] == ["第二卷 潮落", "第一卷 雾起"]
        vback = client.post(f"/api/volumes/{v2['id']}/move?direction=down")
        assert vback.status_code == 200, vback.text
        assert [item["title"] for item in vback.json()] == ["第一卷 雾起", "第二卷 潮落"]

        # 导出备份包含 volumes，项目总览可导入恢复
        exported = client.get(f"/api/projects/{pid}/export?format=json")
        assert exported.status_code == 200, exported.text
        payload = exported.json()
        assert len(payload.get("volumes", [])) == 2
        assert any(ch["volume_id"] == v1["id"] for ch in payload["chapters"])
        assert payload["project"]["chapter_target_words"] == 2500

        imported = client.post(
            "/api/projects/import",
            files={"file": ("backup.json", json.dumps(payload).encode("utf-8"), "application/json")},
        )
        assert imported.status_code == 201, imported.text
        imported_body = imported.json()
        new_pid = imported_body["project"]["id"]
        assert "导入副本" in imported_body["project"]["title"]
        new_overview = client.get(f"/api/projects/{new_pid}/overview")
        assert new_overview.status_code == 200, new_overview.text
        new_data = new_overview.json()
        assert new_data["stats"]["volume_count"] == 2
        assert new_data["stats"]["chapter_count"] == 3
        assert new_data["stats"]["chapter_target_words"] == 2500
        new_volumes = {item["title"]: item for item in new_data["volumes"]}
        assert new_volumes["第一卷 雾起"]["chapter_count"] == 1
        assert new_volumes["第二卷 潮落"]["chapter_count"] == 2
        new_chapters = {item["title"]: item for item in new_data["chapters"]}
        assert new_chapters["第一章 旧信"]["volume_id"] == new_volumes["第一卷 雾起"]["id"]
        assert new_chapters["第一章 旧信"]["target_words"] == 3000
        assert new_chapters["第三章 回声"]["volume_id"] == new_volumes["第二卷 潮落"]["id"]
        assert new_chapters["第三章 回声"]["target_words"] == 1800

        # 删除分卷：章节回到未分卷，不丢章节
        deleted = client.delete(f"/api/volumes/{v2['id']}")
        assert deleted.status_code == 204, deleted.text
        after_delete = client.get(f"/api/projects/{pid}/overview").json()
        assert after_delete["stats"]["volume_count"] == 1
        assert after_delete["stats"]["chapter_count"] == 3
        assert after_delete["unassigned"]["chapter_count"] == 2
        assert after_delete["volumes"][0]["title"] == "第一卷 雾起"

        # 分卷数量上限
        extra = []
        for index in range(30):
            res = client.post(
                f"/api/projects/{pid}/volumes",
                json={"title": f"批量分卷 {index + 1}"},
            )
            if res.status_code == 201:
                extra.append(res.json())
            else:
                assert res.status_code == 400, res.text
                break
        assert len(extra) == 29, len(extra)

    print("STRUCTURE_OVERVIEW_FLOW_OK")


if __name__ == "__main__":
    main()