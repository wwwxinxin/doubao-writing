"""设定资料库 + 关系网 + 上下文注入 + 备份兼容冒烟测试。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_settings_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.agents.blueprint_agent import BlueprintAgent  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, Project  # noqa: E402
from app.services import fact_service  # noqa: E402


def create_entry(client: TestClient, pid: str, **payload):
    response = client.post(f"/api/projects/{pid}/settings-library/entries", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def main() -> None:
    with TestClient(app) as client:
        created = client.post(
            "/api/projects",
            json={
                "title": "雾港设定测试",
                "genre": "悬疑",
                "logline": "灯塔看守人寻找失踪的姐姐。",
            },
        )
        assert created.status_code == 201, created.text
        pid = created.json()["id"]

        # 空库时总览提示建立设定资料库
        overview = client.get(f"/api/projects/{pid}/overview")
        assert overview.status_code == 200, overview.text
        data = overview.json()
        assert data["settings"]["entry_count"] == 0
        assert data["settings"]["relationship_count"] == 0
        assert any(todo["key"] == "settings" for todo in data["todos"])

        world = create_entry(
            client,
            pid,
            category="world",
            name="雾港规则",
            role="世界规则",
            status="active",
            summary="每天午夜雾潮上涨，灯塔钟声可以暂时驱散浓雾。",
            details="钟声由灯塔看守人亲手敲响才有效，外人无法启动。",
            tags=["雾潮", "灯塔", "规则"],
        )
        char1 = create_entry(
            client,
            pid,
            category="character",
            name="周砚",
            role="主角",
            status="active",
            summary="灯塔看守人，执着寻找十年前失踪的姐姐。",
            details="左手有旧烫伤，熟悉雾港所有暗礁航道。",
            tags=["灯塔", "主角"],
            first_chapter_no=1,
        )
        char2 = create_entry(
            client,
            pid,
            category="character",
            name="周宁",
            role="关键人物",
            status="missing",
            summary="周砚的姐姐，十年前在雾港失踪。",
            details="失踪前留下半张海图。",
            tags=["姐姐", "失踪"],
            first_chapter_no=1,
            last_chapter_no=1,
        )
        faction = create_entry(
            client,
            pid,
            category="faction",
            name="灯塔管理局",
            role="官方机构",
            status="active",
            summary="负责雾港灯塔与钟楼，但对外隐瞒雾潮真相。",
            tags=["官方", "对立"],
        )
        location = create_entry(
            client,
            pid,
            category="location",
            name="雾港灯塔",
            role="核心地点",
            status="active",
            summary="建于礁石上的旧灯塔，地下有被封住的钟室。",
            tags=["灯塔", "钟声"],
        )
        item = create_entry(
            client,
            pid,
            category="item",
            name="旧铜钥匙",
            role="关键道具",
            status="active",
            summary="可以打开灯塔地下钟室的铜钥匙。",
            tags=["钟室"],
        )

        # 校验：同名冲突、非法分类、章节范围
        dup = client.post(
            f"/api/projects/{pid}/settings-library/entries",
            json={"category": "character", "name": "周砚"},
        )
        assert dup.status_code == 409, dup.text
        bad_cat = client.post(
            f"/api/projects/{pid}/settings-library/entries",
            json={"category": "spaceship", "name": "企业号"},
        )
        assert bad_cat.status_code == 400, bad_cat.text
        bad_range = client.post(
            f"/api/projects/{pid}/settings-library/entries",
            json={
                "category": "character",
                "name": "错误章节",
                "first_chapter_no": 10,
                "last_chapter_no": 2,
            },
        )
        assert bad_range.status_code == 400, bad_range.text

        # 关系：正常、自连、跨项目
        rel1 = client.post(
            f"/api/projects/{pid}/settings-library/relationships",
            json={
                "source_id": char1["id"],
                "target_id": char2["id"],
                "relation_type": "亲属",
                "description": "失散十年的姐弟",
            },
        )
        assert rel1.status_code == 201, rel1.text
        rel1_data = rel1.json()
        assert rel1_data["source_name"] == "周砚"
        assert rel1_data["target_name"] == "周宁"

        rel2 = client.post(
            f"/api/projects/{pid}/settings-library/relationships",
            json={
                "source_id": char1["id"],
                "target_id": faction["id"],
                "relation_type": "所属",
                "description": "名义上的雇佣关系，实际互相提防",
            },
        )
        assert rel2.status_code == 201, rel2.text

        self_rel = client.post(
            f"/api/projects/{pid}/settings-library/relationships",
            json={
                "source_id": char1["id"],
                "target_id": char1["id"],
                "relation_type": "自我",
            },
        )
        assert self_rel.status_code == 400, self_rel.text

        other = client.post("/api/projects", json={"title": "另一个项目"}).json()
        cross_source = create_entry(
            client,
            other["id"],
            category="character",
            name="外部人物",
        )
        cross_rel = client.post(
            f"/api/projects/{pid}/settings-library/relationships",
            json={
                "source_id": char1["id"],
                "target_id": cross_source["id"],
                "relation_type": "朋友",
            },
        )
        assert cross_rel.status_code == 400, cross_rel.text

        # 更新关系
        updated_rel = client.patch(
            f"/api/settings-library/relationships/{rel1_data['id']}",
            json={"relation_type": "姐弟", "status": "secret", "description": "对外保密"},
        )
        assert updated_rel.status_code == 200, updated_rel.text
        assert updated_rel.json()["relation_type"] == "姐弟"
        assert updated_rel.json()["status"] == "secret"

        # 更新设定
        updated_char1 = client.patch(
            f"/api/settings-library/entries/{char1['id']}",
            json={"status": "active", "tags": ["灯塔", "主角", "钟声"], "role": "灯塔看守人"},
        )
        assert updated_char1.status_code == 200, updated_char1.text
        assert updated_char1.json()["role"] == "灯塔看守人"
        assert "钟声" in updated_char1.json()["tags"]

        library = client.get(f"/api/projects/{pid}/settings-library").json()
        assert library["counts"] == {
            "total": 6,
            "character": 2,
            "faction": 1,
            "location": 1,
            "item": 1,
            "world": 1,
            "relationship": 2,
        }, library["counts"]

        # 新建章节并检查上下文预览与注入
        chapter_resp = client.post(
            f"/api/chapters/project/{pid}",
            json={
                "title": "回到雾港灯塔",
                "summary": "周砚带着旧铜钥匙回到雾港灯塔，寻找姐姐周宁留下的钟室线索。",
            },
        )
        assert chapter_resp.status_code == 201, chapter_resp.text
        chapter_id = chapter_resp.json()["id"]

        preview = client.get(
            f"/api/projects/{pid}/settings-library/context-preview",
            params={"chapter_id": chapter_id},
        )
        assert preview.status_code == 200, preview.text
        preview_data = preview.json()
        text = preview_data["text"]
        assert "设定资料库" in text
        assert "雾港规则" in text
        assert "周砚" in text and "周宁" in text
        assert "雾港灯塔" in text
        assert "旧铜钥匙" in text
        assert "姐弟" in text
        assert preview_data["char_count"] <= preview_data["max_chars"]
        assert preview_data["library_entry_count"] == 6
        assert preview_data["relationship_count"] >= 2

        # 连续性上下文 / 正文、审稿、修复都会拿到设定
        with Session(engine) as session:
            chapter = session.get(Chapter, chapter_id)
            project = session.get(Project, pid)
            assert chapter is not None and project is not None
            bundle = fact_service.build_continuity_bundle(session, pid, chapter)
            assert bundle["stats"]["settings_included"] is True
            assert bundle["stats"]["settings_chars"] > 0
            assert "雾港规则" in bundle["context"]
            assert "周砚" in bundle["context"]

            messages = BlueprintAgent.build_messages(
                project=project,
                chapter=chapter,
                l1_markdown="总纲",
                l2_markdown="卷纲",
                setting_context=text,
            )
            assert "设定资料库" in messages[1]["content"]
            assert "雾港规则" in messages[1]["content"]

        # 总览统计融合
        overview = client.get(f"/api/projects/{pid}/overview").json()
        assert overview["settings"]["entry_count"] == 6
        assert overview["settings"]["relationship_count"] == 2
        assert overview["settings"]["by_category"]["character"] == 2
        assert not any(todo["key"] == "settings" for todo in overview["todos"])

        # 导出 / 导入：设定和关系一起带走，ID 重映射
        exported = client.get(f"/api/projects/{pid}/export?format=json")
        assert exported.status_code == 200, exported.text
        backup = exported.json()
        assert len(backup["setting_entries"]) == 6
        assert len(backup["setting_relationships"]) == 2

        imported = client.post(
            "/api/projects/import",
            files={"file": ("backup.json", json.dumps(backup, ensure_ascii=False).encode("utf-8"), "application/json")},
        )
        assert imported.status_code == 201, imported.text
        new_pid = imported.json()["project"]["id"]
        imported_library = client.get(f"/api/projects/{new_pid}/settings-library").json()
        assert imported_library["counts"]["total"] == 6
        assert imported_library["counts"]["relationship"] == 2
        names = {entry["name"] for entry in imported_library["entries"]}
        assert {"周砚", "周宁", "雾港规则", "旧铜钥匙"} <= names
        assert all(
            rel["source_name"] != "已删除设定" and rel["target_name"] != "已删除设定"
            for rel in imported_library["relationships"]
        )
        old_ids = {entry["id"] for entry in library["entries"]}
        new_ids = {entry["id"] for entry in imported_library["entries"]}
        assert old_ids.isdisjoint(new_ids)

        # 旧备份不含设定字段仍能导入
        legacy_backup = dict(backup)
        legacy_backup.pop("setting_entries")
        legacy_backup.pop("setting_relationships")
        legacy_import = client.post(
            "/api/projects/import",
            files={"file": ("legacy.json", json.dumps(legacy_backup, ensure_ascii=False).encode("utf-8"), "application/json")},
        )
        assert legacy_import.status_code == 201, legacy_import.text
        legacy_pid = legacy_import.json()["project"]["id"]
        legacy_library = client.get(f"/api/projects/{legacy_pid}/settings-library").json()
        assert legacy_library["counts"]["total"] == 0
        assert legacy_library["counts"]["relationship"] == 0

        # 删除设定会级联删掉相关关系，不误删其他关系
        delete_char2 = client.delete(f"/api/settings-library/entries/{char2['id']}")
        assert delete_char2.status_code == 204, delete_char2.text
        after_delete = client.get(f"/api/projects/{pid}/settings-library").json()
        assert after_delete["counts"]["total"] == 5
        assert after_delete["counts"]["relationship"] == 1
        assert after_delete["relationships"][0]["relation_type"] == "所属"

        # 删除剩余设定和关系
        assert client.delete(f"/api/settings-library/entries/{item['id']}").status_code == 204
        assert client.get(f"/api/projects/{pid}/settings-library").json()["counts"]["total"] == 4

        # 清理另一个项目不存在的引用由上面覆盖；确认空库预览
        other_preview = client.get(
            f"/api/projects/{other['id']}/settings-library/context-preview"
        )
        assert other_preview.status_code == 200
        other_text = other_preview.json()["text"]
        assert "外部人物" in other_text
        assert "周砚" not in other_text

    print("SETTINGS_LIBRARY_FLOW_OK")


if __name__ == "__main__":
    main()