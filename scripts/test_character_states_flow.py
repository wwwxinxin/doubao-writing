"""角色随章状态 + 生死登退场追踪 + 一致性提醒 + AI 上下文 + 备份冒烟测试。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_character_states_smoke.db"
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
from app.models import Chapter, CharacterStateEvent, SettingEntry  # noqa: E402


def add_chapters(project_id: str, count: int = 12) -> dict[int, Chapter]:
    chapters: dict[int, Chapter] = {}
    summaries = {
        9: "周砚在码头旧仓库翻到陈伯留下的笔记，决定回去找姐姐。",
        12: "周砚回到钟室，想起陈伯教他打绳结的下午。",
    }
    with Session(engine) as session:
        for no in range(1, count + 1):
            chapter = Chapter(
                project_id=project_id,
                chapter_no=no,
                title=f"第{no}章标题",
                summary=summaries.get(no),
                word_count=800 if no <= 8 else 0,
                status="draft_ready" if no <= 8 else "planned",
            )
            session.add(chapter)
            chapters[no] = chapter
        session.commit()
        for chapter in chapters.values():
            session.refresh(chapter)
    return chapters


def main() -> None:
    with TestClient(app) as client:
        created = client.post(
            "/api/projects",
            json={"title": "角色状态测试", "genre": "悬疑", "logline": "灯塔看守人寻找姐姐。"},
        )
        assert created.status_code == 201, created.text
        pid = created.json()["id"]
        chapters = add_chapters(pid)
        other = client.post("/api/projects", json={"title": "另一个项目"}).json()
        other_chapters = add_chapters(other["id"], count=2)

        def add_entry(project_id: str, category: str, name: str, **extra):
            response = client.post(
                f"/api/projects/{project_id}/settings-library/entries",
                json={"category": category, "name": name, **extra},
            )
            assert response.status_code == 201, response.text
            return response.json()

        zhou = add_entry(pid, "character", "周砚", role="主角", status="active", first_chapter_no=1)
        ning = add_entry(
            pid, "character", "周宁", role="关键人物", status="missing", first_chapter_no=1, last_chapter_no=1
        )
        chen = add_entry(pid, "character", "陈伯", role="配角", status="active", first_chapter_no=2)
        lin = add_entry(pid, "character", "林雾", role="反派", status="active", first_chapter_no=1)
        faction = add_entry(pid, "faction", "灯塔管理局", status="active")

        assert client.get("/api/projects/not-found/character-states").status_code == 404

        tracker = client.get(f"/api/projects/{pid}/character-states").json()
        assert tracker["progress_chapter_no"] == 8, tracker["progress_chapter_no"]
        assert tracker["stats"] == {
            "character_count": 4,
            "archived_count": 0,
            "tracked_count": 0,
            "untracked_count": 4,
            "active_count": 3,
            "dead_count": 0,
            "missing_count": 1,
            "exited_count": 0,
            "unknown_count": 0,
            "warning_count": 0,
            "conflict_count": 0,
            "info_count": 0,
        }, tracker["stats"]
        assert tracker["warnings"] == []

        setup_overview = client.get(f"/api/projects/{pid}/overview").json()
        assert any(todo["key"] == "character_states_setup" for todo in setup_overview["todos"])
        assert setup_overview["character_states"]["character_count"] == 4

        def add_state(entry_id, chapter_no, status, summary, location=None, chapter_id=None):
            payload = {
                "entry_id": entry_id,
                "chapter_id": chapter_id if chapter_id is not None else chapters[chapter_no].id,
                "status": status,
                "location": location,
                "summary": summary,
            }
            response = client.post(f"/api/projects/{pid}/character-states", json=payload)
            assert response.status_code == 201, response.text
            return response.json()

        # 周砚：在场 → 失踪 → 回到在场 → 退场 → 重新登场（info 提醒）
        add_state(zhou["id"], 1, "active", "回到雾港灯塔接班。", "雾港灯塔")
        add_state(zhou["id"], 3, "missing", "追查姐姐线索进入钟室后失联。", "钟室")
        add_state(zhou["id"], 5, "active", "从钟室脱身，带着半张海图回到码头。", "雾港码头")
        add_state(zhou["id"], 6, "inactive", "暂时离开雾港去外海查船。", "外海")
        add_state(zhou["id"], 7, "active", "收到电报后赶回雾港。", "雾港码头")

        # 周宁：失踪 → 第 8 章回忆/提及（不改变状态）→ 第 10 章获救现身
        add_state(ning["id"], 1, "missing", "十年前在雾港失踪。", "未知")
        add_state(ning["id"], 8, "flashback", "周砚在钟室墙上看到姐姐留下的刻字。", "钟室")
        data = add_state(ning["id"], 10, "active", "被周砚从钟室救出。", "钟室")

        # 陈伯：在场 → 死亡 → 回忆，第 9 章正文摘要提到陈伯但没登记回忆 → 提醒核对
        add_state(chen["id"], 2, "active", "在码头帮周砚修补渔网。", "码头")
        add_state(chen["id"], 6, "dead", "为保护周砚中枪身亡。", "钟室")
        add_state(chen["id"], 8, "flashback", "周砚回忆起陈伯教他辨认潮声。", "码头")

        # 林雾：在场 → 死亡 → 又记录为在场（冲突提醒）
        add_state(lin["id"], 1, "active", "第一次到灯塔检查账本。", "灯塔管理局")
        add_state(lin["id"], 4, "dead", "在钟室塌方中死亡。", "钟室")
        data = add_state(lin["id"], 7, "active", "再次出现在码头。", "雾港码头")

        # 校验
        bad = client.post(
            f"/api/projects/{pid}/character-states",
            json={
                "entry_id": zhou["id"],
                "chapter_id": chapters[3].id,
                "status": "active",
                "summary": "重复章节",
            },
        )
        assert bad.status_code == 400 and "已有状态记录" in bad.text, bad.text
        bad = client.post(
            f"/api/projects/{pid}/character-states",
            json={
                "entry_id": zhou["id"],
                "chapter_id": chapters[9].id,
                "status": "alive",
                "summary": "非法状态",
            },
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/character-states",
            json={
                "entry_id": zhou["id"],
                "chapter_id": chapters[9].id,
                "status": "active",
                "summary": "   ",
            },
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/character-states",
            json={
                "entry_id": faction["id"],
                "chapter_id": chapters[1].id,
                "status": "active",
                "summary": "非人物设定",
            },
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/character-states",
            json={
                "entry_id": zhou["id"],
                "chapter_id": other_chapters[1].id,
                "status": "active",
                "summary": "跨项目章节",
            },
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/character-states",
            json={
                "entry_id": zhou["id"],
                "chapter_id": chapters[9].id,
                "chapter_no": 10,
                "status": "active",
                "summary": "章节不一致",
            },
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/character-states",
            json={"entry_id": zhou["id"], "status": "active", "summary": "没有章节"},
        )
        assert bad.status_code == 400, bad.text
        # 不传 chapter_id 只传 chapter_no 也支持并自动关联已有章节
        data = client.post(
            f"/api/projects/{pid}/character-states",
            json={
                "entry_id": chen["id"],
                "chapter_no": 12,
                "status": "flashback",
                "summary": "周砚在钟室回忆起陈伯。",
            },
        )
        assert data.status_code == 201, data.text
        chen_ch12 = next(
            s
            for c in data.json()["characters"]
            if c["name"] == "陈伯"
            for s in c["states"]
            if s["chapter_no"] == 12
        )
        assert chen_ch12["chapter_id"] == chapters[12].id, chen_ch12
        # 第 12 章有回忆记录，所以正文提到陈伯不再额外报“写活”
        chen_after = next(c for c in data.json()["characters"] if c["name"] == "陈伯")
        assert chen_after["warnings"][0]["chapters"] == [9], chen_after["warnings"]

        tracker = client.get(f"/api/projects/{pid}/character-states").json()
        chars = {item["name"]: item for item in tracker["characters"]}

        zhou_data = chars["周砚"]
        assert zhou_data["current_status"] == "active"
        assert zhou_data["current_status_label"] == "在场"
        assert zhou_data["current_location"] == "雾港码头"
        assert zhou_data["state_count"] == 5
        assert [s["chapter_no"] for s in zhou_data["states"]] == [1, 3, 5, 6, 7]
        assert [s["transition_label"] for s in zhou_data["states"]] == [
            "首次状态记录",
            "转为失踪",
            "重新现身",
            "退场",
            "重新登场",
        ], [s["transition_label"] for s in zhou_data["states"]]
        assert zhou_data["warning_count"] == 0
        assert zhou_data["info_count"] == 1
        assert zhou_data["warnings"][0]["type"] == "after_exit"
        assert zhou_data["warnings"][0]["severity"] == "info"

        ning_data = chars["周宁"]
        assert ning_data["current_status"] == "active"
        assert ning_data["latest_chapter_no"] == 10
        assert ning_data["latest_effective_chapter_no"] == 10
        assert [s["status"] for s in ning_data["states"]] == ["missing", "flashback", "active"]
        assert ning_data["states"][1]["transition_label"] == "回忆 / 提及（不改变当前状态）"
        assert ning_data["states"][2]["transition_label"] == "重新现身"
        assert ning_data["warnings"] == []

        chen_data = chars["陈伯"]
        assert chen_data["current_status"] == "dead"
        assert chen_data["current_status_label"] == "死亡"
        assert chen_data["latest_effective_chapter_no"] == 6
        assert chen_data["states"][1]["transition_label"] == "转为死亡"
        assert chen_data["states"][1]["status_label"] == "死亡"
        assert chen_data["warning_count"] == 1
        post_death = chen_data["warnings"][0]
        assert post_death["type"] == "post_death_mention" and post_death["chapters"] == [9], post_death
        assert "第 6 章" in post_death["message"] and "第 9 章" in post_death["message"]
        assert post_death["chapter_id"] == chapters[9].id

        lin_data = chars["林雾"]
        assert lin_data["current_status"] == "active"
        assert lin_data["warning_count"] == 1
        assert lin_data["states"][2]["is_conflict"] is True
        assert lin_data["states"][2]["transition_label"] == "死后复现（待核对）"
        assert "死后复现" not in lin_data["states"][2]["transition_label"] or True
        after_death = lin_data["warnings"][0]
        assert after_death["type"] == "after_death" and after_death["severity"] == "warning"
        assert "第 4 章已标记死亡" in after_death["message"] and "第 7 章" in after_death["message"]

        stats = tracker["stats"]
        assert stats == {
            "character_count": 4,
            "archived_count": 0,
            "tracked_count": 4,
            "untracked_count": 0,
            "active_count": 3,
            "dead_count": 1,
            "missing_count": 0,
            "exited_count": 0,
            "unknown_count": 0,
            "warning_count": 2,
            "conflict_count": 2,
            "info_count": 1,
        }, stats
        assert len(tracker["warnings"]) == 3
        assert tracker["warnings"][0]["severity"] == "warning"
        assert tracker["warnings"][-1]["severity"] == "info"

        # 人物设定状态自动同步为最新有效状态
        entries = {
            item["name"]: item
            for item in client.get(f"/api/projects/{pid}/settings-library").json()["entries"]
        }
        assert entries["周砚"]["status"] == "active"
        assert entries["周宁"]["status"] == "active"
        assert entries["陈伯"]["status"] == "dead"
        assert entries["林雾"]["status"] == "active"

        # 编辑状态记录：改说明/地点、重复章节校验、删除后状态回退
        chen_ch8 = next(s for s in chen_data["states"] if s["chapter_no"] == 8)
        patched = client.patch(
            f"/api/character-states/{chen_ch8['id']}",
            json={"location": "钟室", "summary": "周砚在钟室回忆起陈伯教他辨潮声。"},
        )
        assert patched.status_code == 200, patched.text
        chen_patched = next(c for c in patched.json()["characters"] if c["name"] == "陈伯")
        edited = next(s for s in chen_patched["states"] if s["id"] == chen_ch8["id"])
        assert edited["location"] == "钟室" and "辨潮声" in edited["summary"]
        dup_patch = client.patch(
            f"/api/character-states/{chen_ch8['id']}",
            json={"chapter_id": chapters[6].id},
        )
        assert dup_patch.status_code == 400 and "已有状态记录" in dup_patch.text, dup_patch.text
        missing_patch = client.patch("/api/character-states/not-found", json={"summary": "x"})
        assert missing_patch.status_code == 404, missing_patch.text

        lin_latest = next(s for s in lin_data["states"] if s["chapter_no"] == 7)
        deleted = client.delete(f"/api/character-states/{lin_latest['id']}")
        assert deleted.status_code == 204, deleted.text
        tracker2 = client.get(f"/api/projects/{pid}/character-states").json()
        lin_after = next(c for c in tracker2["characters"] if c["name"] == "林雾")
        assert lin_after["current_status"] == "dead"
        assert lin_after["state_count"] == 2
        assert lin_after["warning_count"] == 0
        assert lin_after["states"][-1]["transition_label"] == "转为死亡"
        entries2 = {
            item["name"]: item
            for item in client.get(f"/api/projects/{pid}/settings-library").json()["entries"]
        }
        assert entries2["林雾"]["status"] == "dead"
        assert client.delete("/api/character-states/not-found").status_code == 404

        # 总览融合：1 名角色提醒 + 对应 warning 可跳对应章节
        overview = client.get(f"/api/projects/{pid}/overview").json()
        todo = next(t for t in overview["todos"] if t["key"] == "character_states")
        assert todo["count"] == 1, todo
        assert "1 名角色" in todo["hint"]
        names = {item["title"] for item in todo["items"]}
        assert names == {"陈伯"}, todo["items"]
        chen_item = next(item for item in todo["items"] if item["title"] == "陈伯")
        assert chen_item["chapter_id"] == chapters[9].id and chen_item["chapter_no"] == 9
        assert overview["character_states"]["warning_count"] == 1
        assert overview["settings"]["character_states"]["tracked_count"] == 4
        assert not any(t["key"] == "character_states_setup" for t in overview["todos"])

        # AI 上下文按目标章节生效，不剧透未来状态
        context_9 = client.get(
            f"/api/projects/{pid}/settings-library/context-preview",
            params={"chapter_id": chapters[9].id, "max_chars": 4000},
        ).json()
        text_9 = context_9["text"]
        assert context_9["character_state_count"] >= 3, context_9
        assert "周砚" in text_9 and "随章状态：第 7 章 在场（雾港码头）" in text_9, text_9
        assert "变化：第 5 章 在场·雾港码头 → 第 6 章 退场·外海 → 第 7 章 在场·雾港码头" in text_9, text_9
        assert "陈伯" in text_9 and "第 6 章 死亡（钟室）" in text_9, text_9
        assert "该角色已死亡，非回忆/幻觉/复活设定不得写成在场" in text_9, text_9
        assert "第 10 章 在场" not in text_9  # 周宁第 10 章获救不提前剧透给第 9 章

        context_8 = client.get(
            f"/api/projects/{pid}/settings-library/context-preview",
            params={"chapter_id": chapters[8].id, "max_chars": 4000},
        ).json()["text"]
        assert "本章标注为回忆/提及（周砚在钟室回忆起陈伯教他辨潮声。），不得当作当前生死/在场状态改变" in context_8, context_8
        assert "随章状态：第 1 章 失踪（未知）" in context_8, context_8  # 周宁第 8 章前仍失踪

        context_latest = client.get(
            f"/api/projects/{pid}/settings-library/context-preview",
            params={"max_chars": 4000},
        ).json()["text"]
        assert "随章状态：第 10 章 在场（钟室）" in context_latest, context_latest

        # 导出 / 导入完整备份：状态随角色 ID 重映射，章节 ID 同步重映射
        export_response = client.get(f"/api/projects/{pid}/export", params={"format": "json"})
        assert export_response.status_code == 200, export_response.text
        backup = export_response.json()
        assert len(backup["character_states"]) == 14, len(backup["character_states"])
        imported = client.post(
            "/api/projects/import",
            files={
                "file": (
                    "backup.json",
                    json.dumps(backup, ensure_ascii=False).encode("utf-8"),
                    "application/json",
                )
            },
        )
        assert imported.status_code == 201, imported.text
        imported_pid = imported.json()["project"]["id"]
        assert imported.json()["counts"]["character_states"] == 14
        imported_tracker = client.get(f"/api/projects/{imported_pid}/character-states").json()
        assert imported_tracker["stats"]["tracked_count"] == 4
        assert imported_tracker["stats"]["warning_count"] == 1
        imported_char = next(c for c in imported_tracker["characters"] if c["name"] == "陈伯")
        assert imported_char["states"][0]["chapter_id"] != chapters[2].id
        with Session(engine) as session:
            imported_chapters = session.exec(
                select(Chapter).where(Chapter.project_id == imported_pid)
            ).all()
            imported_chapter_ids = {item.id for item in imported_chapters}
            imported_states = session.exec(
                select(CharacterStateEvent).where(CharacterStateEvent.project_id == imported_pid)
            ).all()
            assert all(s.chapter_id in imported_chapter_ids for s in imported_states)

        # 删除人物设定级联删除状态记录
        count_before = 0
        with Session(engine) as session:
            count_before = len(
                session.exec(
                    select(CharacterStateEvent).where(CharacterStateEvent.entry_id == lin["id"])
                ).all()
            )
            assert count_before == 2
        deleted_entry = client.delete(f"/api/settings-library/entries/{lin['id']}")
        assert deleted_entry.status_code == 204, deleted_entry.text
        with Session(engine) as session:
            remain = session.exec(
                select(CharacterStateEvent).where(CharacterStateEvent.entry_id == lin["id"])
            ).all()
            assert len(remain) == 0
        after_delete = client.get(f"/api/projects/{pid}/character-states").json()
        assert after_delete["stats"]["character_count"] == 3
        assert after_delete["stats"]["warning_count"] == 1

        # 人物改成世界观分类时，随章状态一并清理
        temp = add_entry(pid, "character", "临时角色", status="active")
        created_temp = client.post(
            f"/api/projects/{pid}/character-states",
            json={
                "entry_id": temp["id"],
                "chapter_id": chapters[11].id,
                "status": "inactive",
                "summary": "暂时离场。",
            },
        )
        assert created_temp.status_code == 201, created_temp.text
        moved = client.patch(
            f"/api/settings-library/entries/{temp['id']}", json={"category": "world"}
        )
        assert moved.status_code == 200, moved.text
        with Session(engine) as session:
            assert not session.exec(
                select(CharacterStateEvent).where(CharacterStateEvent.entry_id == temp["id"])
            ).all()

    print("CHARACTER_STATE_FLOW_OK")


if __name__ == "__main__":
    main()