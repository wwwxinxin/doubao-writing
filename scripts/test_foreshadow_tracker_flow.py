"""伏笔追踪（埋设/推进/回收/长期未回收提醒/待确认线索）冒烟测试。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_foreshadow_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, FactEvent  # noqa: E402


def add_chapters(project_id: str, count: int = 12) -> dict[int, Chapter]:
    chapters: dict[int, Chapter] = {}
    with Session(engine) as session:
        for no in range(1, count + 1):
            chapter = Chapter(
                project_id=project_id,
                chapter_no=no,
                title=f"第{no}章标题",
                word_count=800 if no <= 10 else 0,
                status="draft_ready" if no <= 10 else "planned",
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
            json={"title": "伏笔追踪测试", "genre": "悬疑", "logline": "灯塔下的秘密。"},
        )
        assert created.status_code == 201, created.text
        pid = created.json()["id"]
        chapters = add_chapters(pid)

        # 另一个项目用于跨项目章节校验
        other = client.post("/api/projects", json={"title": "另一个项目"}).json()
        other_chapters = add_chapters(other["id"], count=1)

        assert client.get("/api/projects/not-found/foreshadows").status_code == 404

        empty = client.get(f"/api/projects/{pid}/foreshadows").json()
        assert empty["stats"] == {
            "total": 0,
            "open": 0,
            "advanced": 0,
            "recovered": 0,
            "open_total": 0,
            "needs_reminder": 0,
            "recovery_rate": 0,
            "proposed_count": 0,
        }, empty
        assert empty["foreshadows"] == [] and empty["proposed"] == []

        def create(title, operation, content, chapter_no=None, target_key=None):
            payload = {
                "title": title,
                "operation": operation,
                "content": content,
                "chapter_id": chapters[chapter_no].id if chapter_no else None,
                "target_key": target_key,
            }
            response = client.post(f"/api/projects/{pid}/foreshadows", json=payload)
            assert response.status_code == 201, response.text
            return response.json()

        # 1) 旧铜钥匙：第 1 章埋，写到第 10 章仍未推进，触发长期提醒
        data = create("旧铜钥匙", "plant", "周砚在旧仓库找到刻着“宁”字的铜钥匙。", 1)
        key_old = next(x["key"] for x in data["foreshadows"] if x["title"] == "旧铜钥匙")

        # 2) 半张海图：第 2 章埋，第 4 章推进
        data = create("姐姐的半张海图", "plant", "周宁留下的海图缺了一半。", 2)
        key_map = next(x["key"] for x in data["foreshadows"] if x["title"] == "姐姐的半张海图")
        data = create("姐姐的半张海图", "advance", "周砚在钟室墙上发现另一半海图。", 4, target_key=key_map)
        assert data["stats"]["total"] == 2

        # 3) 灯塔钟声：第 3 章埋，第 5 章推进，第 9 章回收
        data = create("灯塔钟声的秘密", "plant", "钟声能驱散雾潮，但必须看守人亲手敲响。", 3)
        key_bell = next(x["key"] for x in data["foreshadows"] if x["title"] == "灯塔钟声的秘密")
        data = create("灯塔钟声的秘密", "advance", "周砚发现自己敲钟时钟声更亮。", 5, target_key=key_bell)
        data = create("灯塔钟声的秘密", "recover", "周砚在钟室敲响钟声，驱散雾潮并救出姐姐。", 9, target_key=key_bell)

        # 4) 空船上的名字：第 9 章埋，最新进度 10 章，间隔 1 章，不提醒
        data = create("空船上的名字", "plant", "空船船身上刻着陌生的名字。", 9)

        stats = data["stats"]
        assert stats["total"] == 4, stats
        assert stats["open"] == 2, stats
        assert stats["advanced"] == 1, stats
        assert stats["recovered"] == 1, stats
        assert stats["open_total"] == 3, stats
        assert stats["needs_reminder"] == 1, stats
        assert stats["recovery_rate"] == 25, stats
        assert stats["proposed_count"] == 0, stats
        assert data["progress_chapter_no"] == 10, data["progress_chapter_no"]

        by_title = {item["title"]: item for item in data["foreshadows"]}
        old = by_title["旧铜钥匙"]
        assert old["status"] == "open"
        assert old["planted_chapter_no"] == 1 and old["planted_chapter_title"] == "第1章标题"
        assert old["latest_chapter_no"] == 1
        assert old["chapter_gap"] == 9
        assert old["needs_reminder"] is True
        assert "9 章" in old["reminder_reason"], old["reminder_reason"]
        assert len(old["events"]) == 1
        assert old["events"][0]["operation"] == "plant"
        assert old["events"][0]["operation_label"] == "埋设"
        assert old["events"][0]["chapter_no"] == 1
        assert old["events"][0]["chapter_title"] == "第1章标题"

        sea_map = by_title["姐姐的半张海图"]
        assert sea_map["status"] == "advanced"
        assert sea_map["planted_chapter_no"] == 2
        assert sea_map["latest_chapter_no"] == 4
        assert sea_map["latest_chapter_title"] == "第4章标题"
        assert sea_map["chapter_gap"] == 6
        assert sea_map["needs_reminder"] is False
        assert [e["operation"] for e in sea_map["events"]] == ["plant", "advance"]
        assert [e["chapter_no"] for e in sea_map["events"]] == [2, 4]

        bell = by_title["灯塔钟声的秘密"]
        assert bell["status"] == "recovered"
        assert bell["events"][-1]["operation"] == "recover"
        assert bell["events"][-1]["operation_label"] == "回收"
        assert bell["events"][-1]["chapter_no"] == 9
        assert bell["needs_reminder"] is False

        # 校验
        bad = client.post(
            f"/api/projects/{pid}/foreshadows",
            json={"title": "坏操作", "operation": "delete", "content": "x"},
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/foreshadows",
            json={"title": "  ", "operation": "plant", "content": "x"},
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/foreshadows",
            json={"title": "", "operation": "advance", "content": "x"},
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/foreshadows",
            json={"title": "空内容", "operation": "plant", "content": "   "},
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/foreshadows",
            json={"title": "空内容", "operation": "plant", "content": "   "},
        )
        assert bad.status_code == 400, bad.text
        bad = client.post(
            f"/api/projects/{pid}/foreshadows",
            json={
                "title": "跨项目章节",
                "operation": "plant",
                "content": "x",
                "chapter_id": other_chapters[1].id,
            },
        )
        assert bad.status_code == 400, bad.text

        # 总览待办融合：未回收 3 条，其中 1 条长期未推进
        overview = client.get(f"/api/projects/{pid}/overview").json()
        todo = next(t for t in overview["todos"] if t["key"] == "foreshadows")
        assert todo["count"] == 3, todo
        assert "1 条长期未推进" in todo["hint"], todo["hint"]
        assert any(item["title"] == "旧铜钥匙" and "9 章" in item["detail"] for item in todo["items"]), todo["items"]
        assert todo["items"][0]["title"] == "旧铜钥匙", todo["items"]
        assert overview["continuity"]["open_foreshadow_count"] == 3
        assert overview["continuity"]["stale_foreshadow_count"] == 1

        # 连续性总览也包含每个伏笔的事件明细
        continuity = client.get(f"/api/projects/{pid}/continuity/overview").json()
        c_bell = next(x for x in continuity["foreshadows"] if x["title"] == "灯塔钟声的秘密")
        assert len(c_bell["events"]) == 3

        # 待确认的 AI 伏笔线索
        with Session(engine) as session:
            proposed = FactEvent(
                project_id=pid,
                chapter_id=chapters[10].id,
                event_type="foreshadow_plant",
                entity_type="foreshadow",
                entity_name="雾中的第二盏灯",
                content="雾里隐约出现第二盏灯，似乎有人在另一座灯塔值守。",
                payload_json=json.dumps(
                    {"foreshadow_key": "fog_second_lamp", "foreshadow_title": "雾中的第二盏灯"},
                    ensure_ascii=False,
                ),
                source="ai",
                status="proposed",
                confidence=0.8,
            )
            session.add(proposed)
            session.commit()
            session.refresh(proposed)
            proposed_id = proposed.id

        tracker = client.get(f"/api/projects/{pid}/foreshadows").json()
        assert tracker["stats"]["proposed_count"] == 1, tracker["stats"]
        item = tracker["proposed"][0]
        assert item["id"] == proposed_id
        assert item["title"] == "雾中的第二盏灯"
        assert item["chapter_no"] == 10 and item["chapter_title"] == "第10章标题"
        assert item["operation"] == "plant" and item["operation_label"] == "埋设"

        confirmed = client.post(f"/api/facts/{proposed_id}/confirm")
        assert confirmed.status_code == 200, confirmed.text
        tracker = client.get(f"/api/projects/{pid}/foreshadows").json()
        assert tracker["stats"]["proposed_count"] == 0
        assert tracker["stats"]["total"] == 5
        assert tracker["stats"]["open_total"] == 4
        lamp = next(x for x in tracker["foreshadows"] if x["title"] == "雾中的第二盏灯")
        assert lamp["planted_chapter_no"] == 10
        assert lamp["needs_reminder"] is False

    print("FORESHADOW_TRACKER_FLOW_OK")


if __name__ == "__main__":
    main()