"""一致性检查 / 冲突提醒：聚合规则、忽略恢复、总览待办、备份导入导出冒烟测试。"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_consistency_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Chapter,
    ChapterVersion,
    ConsistencyDismissal,
    FactEvent,
    SettingEntry,
    SettingRelationship,
)
from app.services import fact_service  # noqa: E402


def main() -> None:
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200, health.text

        empty_pid = client.post("/api/projects", json={"title": "空项目"}).json()["id"]
        empty = client.get(f"/api/projects/{empty_pid}/consistency").json()
        assert empty["stats"]["warning_count"] == 0, empty
        assert empty["stats"]["info_count"] == 0, empty
        assert empty["stats"]["checks_run"] == 12, empty["stats"]
        assert empty["stats"]["checks_passed"] == 12, empty["stats"]
        assert empty["issues"] == []
        assert [item["key"] for item in empty["categories"]] == [
            "character",
            "foreshadow",
            "setting",
            "structure",
            "fact",
        ]
        assert len(empty["checks"]) == 12
        assert all(item["status"] == "ok" for item in empty["checks"])
        assert client.get("/api/projects/not-found/consistency").status_code == 404
        assert (
            client.post(
                f"/api/projects/{empty_pid}/consistency/dismiss",
                json={"issue_key": "ghost:key"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                f"/api/projects/{empty_pid}/consistency/restore",
                json={"issue_key": "ghost:key"},
            ).status_code
            == 400
        )

        created = client.post(
            "/api/projects",
            json={"title": "一致性检查测试", "genre": "悬疑", "logline": "灯塔与钟楼。"},
        )
        assert created.status_code == 201, created.text
        pid = created.json()["id"]
        other = client.post("/api/projects", json={"title": "另一个项目"}).json()
        other_pid = other["id"]

        # 章节：1..12 跳过 3；第 2 章标记已写但缺少正文版本；第 5 章摘要提到已死亡的陈伯
        chapters: dict[int, Chapter] = {}
        with Session(engine) as session:
            for no in [1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12]:
                written = no in {1, 2, 4, 5, 6, 7, 8, 9, 10}
                summary = "陈伯留下的旧笔记被翻出来。" if no == 5 else None
                chapter = Chapter(
                    project_id=pid,
                    chapter_no=no,
                    title=f"第{no}章",
                    summary=summary,
                    word_count=800 if written else 0,
                    status="draft_ready" if written else "planned",
                )
                session.add(chapter)
                chapters[no] = chapter
            session.commit()
            for no in chapters:
                session.refresh(chapters[no])
            for no in [1, 4, 5, 6, 7, 8, 9, 10]:
                version = ChapterVersion(
                    chapter_id=chapters[no].id,
                    version_no=1,
                    kind="ai_draft",
                    label="初稿",
                    content_md=f"第 {no} 章正文内容。",
                    content_hash=f"hash-{no}",
                )
                session.add(version)
                session.commit()
                session.refresh(version)
                chapters[no].current_version_id = version.id
                session.add(chapters[no])
            session.commit()
            chapter_ids = {no: chapter.id for no, chapter in chapters.items()}

        def add_entry(project_id: str, category: str, name: str, **extra):
            response = client.post(
                f"/api/projects/{project_id}/settings-library/entries",
                json={"category": category, "name": name, **extra},
            )
            assert response.status_code == 201, response.text
            return response.json()

        zhou = add_entry(
            pid, "character", "周砚", role="主角", status="active", first_chapter_no=1
        )
        chen = add_entry(
            pid, "character", "陈伯", role="配角", status="active", first_chapter_no=1
        )
        # 接口已拦截同分类重名；这里直接写入旧数据/导入场景可能留下的重复条目，验证检查规则
        with Session(engine) as session:
            chen_dup = SettingEntry(
                project_id=pid,
                category="character",
                name="陈伯",
                role="替补",
                status="active",
            )
            session.add(chen_dup)
            session.commit()
            session.refresh(chen_dup)
            chen_dup = chen_dup.model_dump()
        # 接口已校验章节顺序；这里模拟旧数据把退场章节改到首次登场之前
        lin = add_entry(
            pid,
            "character",
            "林雾",
            role="反派",
            status="active",
            first_chapter_no=8,
            last_chapter_no=10,
        )
        with Session(engine) as session:
            lin_row = session.get(SettingEntry, lin["id"])
            assert lin_row is not None
            lin_row.last_chapter_no = 2
            session.add(lin_row)
            session.commit()
        faction = add_entry(pid, "faction", "灯塔管理局", status="active")
        other_entry = add_entry(other_pid, "character", "别人家的角色", status="active")

        relation = client.post(
            f"/api/projects/{pid}/settings-library/relationships",
            json={
                "source_id": zhou["id"],
                "target_id": faction["id"],
                "relation_type": "隶属",
            },
        )
        assert relation.status_code == 201, relation.text
        with Session(engine) as session:
            session.add(
                SettingRelationship(
                    project_id=pid,
                    source_id=zhou["id"],
                    target_id=zhou["id"],
                    relation_type="镜像",
                )
            )
            session.add(
                SettingRelationship(
                    project_id=pid,
                    source_id=zhou["id"],
                    target_id="ghost-entry-id",
                    relation_type="旧识",
                )
            )
            session.commit()

        def add_state(entry_id: str, status: str, chapter_no: int):
            response = client.post(
                f"/api/projects/{pid}/character-states",
                json={
                    "entry_id": entry_id,
                    "status": status,
                    "summary": f"第{chapter_no}章状态",
                    "chapter_no": chapter_no,
                },
            )
            assert response.status_code == 201, response.text
            return response.json()

        add_state(zhou["id"], "active", 1)
        add_state(chen["id"], "active", 1)
        add_state(chen["id"], "dead", 4)
        add_state(chen["id"], "active", 6)
        add_state(lin["id"], "inactive", 4)
        add_state(lin["id"], "active", 6)
        add_state(zhou["id"], "active", 99)

        # 制造人物设定状态与随章状态不同步
        with Session(engine) as session:
            zhou_row = session.get(SettingEntry, zhou["id"])
            assert zhou_row is not None
            zhou_row.status = "dead"
            session.add(zhou_row)
            session.commit()

        # 伏笔：一条正常埋设但长期未推进；一条只有推进没有埋设
        planted = client.post(
            f"/api/projects/{pid}/foreshadows",
            json={
                "title": "钟楼钥匙",
                "operation": "plant",
                "content": "周砚在抽屉里发现一把生锈的钥匙。",
                "chapter_id": chapter_ids[1],
            },
        )
        assert planted.status_code == 201, planted.text
        with Session(engine) as session:
            fact_service.create_manual_foreshadow_event(
                session,
                project_id=pid,
                title="半张船票",
                operation="advance",
                content="船票背面出现新的日期。",
                chapter_id=chapter_ids[4],
            )

        # 事实账本孤儿章节记录
        with Session(engine) as session:
            session.add(
                FactEvent(
                    project_id=pid,
                    chapter_id="ghost-chapter-id",
                    event_type="fact",
                    entity_type="character",
                    entity_name="周砚",
                    content="旧章节里的一条事实。",
                    status="confirmed",
                )
            )
            session.commit()

        tracker = client.get(f"/api/projects/{pid}/consistency").json()
        assert tracker["stats"]["warning_count"] == 11, tracker["stats"]
        assert tracker["stats"]["info_count"] == 3, tracker["stats"]
        assert tracker["stats"]["active_count"] == 14, tracker["stats"]
        assert tracker["stats"]["dismissed_count"] == 0
        assert tracker["stats"]["total_count"] == 14
        assert tracker["stats"]["checks_with_issues"] == 12 - 0, tracker["stats"]
        assert tracker["stats"]["checks_passed"] == 0, tracker["stats"]

        issues = tracker["issues"]
        by_type: dict[str, list[dict]] = {}
        for issue in issues:
            by_type.setdefault(issue["type"], []).append(issue)
        expected_types = {
            "after_death",
            "post_death_mention",
            "after_exit",
            "status_mismatch",
            "orphan_state_chapter",
            "missing_plant",
            "foreshadow_stale",
            "duplicate_name",
            "invalid_chapter_range",
            "dangling_relation",
            "self_relation",
            "chapter_gaps",
            "missing_version",
            "orphan_fact_chapter",
        }
        assert expected_types <= set(by_type), sorted(by_type)
        assert len(by_type["chapter_gaps"]) == 1 and by_type["chapter_gaps"][0]["chapters"] == [3]
        assert by_type["chapter_gaps"][0]["severity"] == "info"
        assert "第 3 章" in by_type["chapter_gaps"][0]["title"]
        assert len(by_type["duplicate_name"]) == 1
        assert "陈伯" in by_type["duplicate_name"][0]["title"]
        assert len(by_type["after_death"]) == 1
        assert by_type["after_death"][0]["chapter_no"] == 6
        assert len(by_type["post_death_mention"]) == 1
        assert by_type["post_death_mention"][0]["chapter_no"] == 5
        assert len(by_type["after_exit"]) == 1 and by_type["after_exit"][0]["severity"] == "info"
        assert len(by_type["status_mismatch"]) == 1
        assert "死亡" in by_type["status_mismatch"][0]["message"]
        assert len(by_type["orphan_state_chapter"]) == 1
        assert by_type["orphan_state_chapter"][0]["chapter_no"] == 99
        assert len(by_type["foreshadow_stale"]) == 1
        assert "钟楼钥匙" in by_type["foreshadow_stale"][0]["title"]
        assert len(by_type["missing_plant"]) == 1
        assert "半张船票" in by_type["missing_plant"][0]["title"]
        assert len(by_type["dangling_relation"]) == 1
        assert len(by_type["self_relation"]) == 1 and by_type["self_relation"][0]["severity"] == "info"
        assert len(by_type["missing_version"]) == 1
        assert by_type["missing_version"][0]["chapter_no"] == 2
        assert len(by_type["orphan_fact_chapter"]) == 1
        assert by_type["orphan_fact_chapter"][0]["category"] == "fact"
        # 章节限定到本项目：其他项目的设定不会误报
        for issue in issues:
            assert "别人家的角色" not in issue["title"] and other_entry["name"] not in issue["message"]

        categories = {item["key"]: item for item in tracker["categories"]}
        assert categories["character"]["warning_count"] == 4
        assert categories["character"]["info_count"] == 1
        assert categories["foreshadow"]["warning_count"] == 2
        assert categories["setting"]["warning_count"] == 3
        assert categories["setting"]["info_count"] == 1
        assert categories["structure"]["warning_count"] == 1
        assert categories["structure"]["info_count"] == 1
        assert categories["fact"]["warning_count"] == 1
        assert tracker["checks"][0]["status"] == "issue"
        assert all(item["status"] == "issue" for item in tracker["checks"])

        # 总览：第 9 个一致性统计 + 去重后的待办
        overview = client.get(f"/api/projects/{pid}/overview").json()
        assert overview["consistency"]["warning_count"] == 11
        assert overview["consistency"]["info_count"] == 3
        assert overview["consistency"]["extra_warning_count"] == 8
        todo_by_key = {item["key"]: item for item in overview["todos"]}
        assert todo_by_key["consistency"]["count"] == 8
        assert len(todo_by_key["consistency"]["items"]) == 6
        assert "character_states" in todo_by_key
        assert "foreshadows" in todo_by_key
        assert todo_by_key["character_states"]["count"] == 1

        # 忽略角色死亡后复出提醒
        after_death_key = by_type["after_death"][0]["key"]
        dismissed = client.post(
            f"/api/projects/{pid}/consistency/dismiss",
            json={"issue_key": after_death_key, "note": "剧情是假死"},
        )
        assert dismissed.status_code == 200, dismissed.text
        dtracker = dismissed.json()
        assert dtracker["stats"]["warning_count"] == 10
        assert dtracker["stats"]["dismissed_count"] == 1
        assert dtracker["stats"]["total_count"] == 14
        target = next(item for item in dtracker["issues"] if item["key"] == after_death_key)
        assert target["dismissed"] is True
        assert target["dismissal_note"] == "剧情是假死"
        assert target["dismissed_at"]
        # 已忽略项排在列表末尾
        assert dtracker["issues"][-1]["key"] == after_death_key or all(
            item["dismissed"] for item in dtracker["issues"][-dtracker["stats"]["dismissed_count"] :]
        )
        dcat = {item["key"]: item for item in dtracker["categories"]}
        assert dcat["character"]["warning_count"] == 3
        assert dcat["character"]["dismissed_count"] == 1
        with Session(engine) as session:
            rows = session.exec(
                select(ConsistencyDismissal).where(ConsistencyDismissal.project_id == pid)
            ).all()
            assert len(rows) == 1 and rows[0].note == "剧情是假死"

        # 重复忽略同一项只更新备注，不新增记录；空备注可以清空
        again = client.post(
            f"/api/projects/{pid}/consistency/dismiss",
            json={"issue_key": after_death_key, "note": ""},
        )
        assert again.status_code == 200, again.text
        again_data = again.json()
        assert again_data["stats"]["dismissed_count"] == 1
        target = next(item for item in again_data["issues"] if item["key"] == after_death_key)
        assert target["dismissal_note"] is None
        with Session(engine) as session:
            assert len(
                session.exec(
                    select(ConsistencyDismissal).where(ConsistencyDismissal.project_id == pid)
                ).all()
            ) == 1

        # 忽略设定重名：总览额外待办同步减少 1
        dup_key = by_type["duplicate_name"][0]["key"]
        client.post(
            f"/api/projects/{pid}/consistency/dismiss",
            json={"issue_key": dup_key, "note": "双胞胎设定"},
        )
        overview_after_dismiss = client.get(f"/api/projects/{pid}/overview").json()
        assert overview_after_dismiss["consistency"]["warning_count"] == 9
        assert overview_after_dismiss["consistency"]["extra_warning_count"] == 7
        todo_after = {item["key"]: item for item in overview_after_dismiss["todos"]}
        assert todo_after["consistency"]["count"] == 7

        # 备份含忽略记录，导入后依然生效
        exported = client.get(f"/api/projects/{pid}/export?format=json")
        assert exported.status_code == 200, exported.text
        payload = exported.json()
        assert len(payload.get("consistency_dismissals") or []) == 2, payload.keys()
        assert {row["issue_key"] for row in payload["consistency_dismissals"]} == {
            after_death_key,
            dup_key,
        }
        imported = client.post(
            "/api/projects/import",
            files={
                "file": (
                    "consistency_backup.json",
                    io.BytesIO(json.dumps(payload, ensure_ascii=False).encode("utf-8")),
                    "application/json",
                )
            },
        )
        assert imported.status_code == 201, imported.text
        imported_pid = imported.json()["project"]["id"]
        assert imported.json()["counts"]["consistency_dismissals"] == 2
        imported_tracker = client.get(f"/api/projects/{imported_pid}/consistency").json()
        assert imported_tracker["stats"]["dismissed_count"] == 2, imported_tracker["stats"]
        imported_issues = {item["key"]: item for item in imported_tracker["issues"]}
        assert imported_issues[after_death_key]["dismissed"] is True
        assert imported_issues[dup_key]["dismissed"] is True
        assert imported_issues[dup_key]["category"] == "setting"

        # 恢复提醒
        restored = client.post(
            f"/api/projects/{pid}/consistency/restore",
            json={"issue_key": after_death_key},
        )
        assert restored.status_code == 200, restored.text
        rtracker = restored.json()
        assert rtracker["stats"]["warning_count"] == 10
        assert rtracker["stats"]["dismissed_count"] == 1
        target = next(item for item in rtracker["issues"] if item["key"] == after_death_key)
        assert target["dismissed"] is False
        # 重复恢复幂等
        restored_again = client.post(
            f"/api/projects/{pid}/consistency/restore",
            json={"issue_key": after_death_key},
        )
        assert restored_again.status_code == 200, restored_again.text
        assert restored_again.json()["stats"]["dismissed_count"] == 1

        # 修复人物设定状态后，不同步提醒消失
        fixed = client.patch(
            f"/api/settings-library/entries/{zhou['id']}",
            json={"status": "active"},
        )
        assert fixed.status_code == 200, fixed.text
        fixed_tracker = client.get(f"/api/projects/{pid}/consistency").json()
        assert not any(item["type"] == "status_mismatch" for item in fixed_tracker["issues"])
        assert fixed_tracker["stats"]["warning_count"] == 9

        # 修复第 2 章正文版本后，版本缺失提醒消失
        with Session(engine) as session:
            chapter2 = session.get(Chapter, chapter_ids[2])
            assert chapter2 is not None
            version = ChapterVersion(
                chapter_id=chapter2.id,
                version_no=2,
                kind="manual_save",
                content_md="补回的正文。",
                content_hash="hash-2-fix",
            )
            session.add(version)
            session.commit()
            session.refresh(version)
            chapter2.current_version_id = version.id
            session.add(chapter2)
            session.commit()
        fixed_tracker = client.get(f"/api/projects/{pid}/consistency").json()
        assert not any(item["type"] == "missing_version" for item in fixed_tracker["issues"])
        assert fixed_tracker["stats"]["warning_count"] == 8

        # 删除人物设定重名之外的总览：额外待办应随 warning 数量同步
        overview_final = client.get(f"/api/projects/{pid}/overview").json()
        assert overview_final["consistency"]["warning_count"] == 8
        # 陈伯重名仍处于忽略；status_mismatch、missing_version 已修复
        # 剩余 active extra warnings：缺埋设、孤儿状态、损坏关系、章节范围、事实孤儿 = 5
        assert overview_final["consistency"]["extra_warning_count"] == 5, overview_final["consistency"]
        todo_final = {item["key"]: item for item in overview_final["todos"]}
        assert todo_final["consistency"]["count"] == 5
        print("CONSISTENCY_FLOW_OK")


if __name__ == "__main__":
    main()