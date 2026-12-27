"""写作统计 / 每日字数目标：增量口径、时区归日、连续达标、总览与备份导入导出冒烟测试。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_stats_smoke.db"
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
from app.models import Chapter, ChapterVersion, WritingGoal  # noqa: E402

LOCAL_TZ = datetime.now().astimezone().tzinfo
TODAY = datetime.now().astimezone().date()
WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def day_offset(offset: int):
    return TODAY - timedelta(days=offset)


def local_to_utc(day, hour: int = 12, minute: int = 0) -> datetime:
    local_value = datetime.combine(day, time(hour, minute), tzinfo=LOCAL_TZ)
    return local_value.astimezone(timezone.utc)


def add_version(
    session: Session,
    chapter_id: str,
    version_no: int,
    words: int,
    day,
    *,
    hour: int = 12,
    minute: int = 0,
    kind: str = "manual_save",
    source: str = "manual",
    label: str | None = None,
) -> ChapterVersion:
    content = "码" * words
    version = ChapterVersion(
        chapter_id=chapter_id,
        version_no=version_no,
        kind=kind,
        label=label or f"v{version_no}",
        content_md=content,
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        source=source,
        created_at=local_to_utc(day, hour, minute),
    )
    session.add(version)
    session.commit()
    session.refresh(version)
    return version


def main() -> None:
    with TestClient(app) as client:
        created = client.post(
            "/api/projects",
            json={"title": "写作统计测试", "genre": "悬疑", "logline": "灯塔与旧信。"},
        )
        assert created.status_code == 201, created.text
        pid = created.json()["id"]

        empty_project = client.post("/api/projects", json={"title": "空白项目"})
        assert empty_project.status_code == 201, empty_project.text
        empty_pid = empty_project.json()["id"]

        # 空项目默认：默认日目标 2000、没有章节时不产生日更待办
        stats = client.get(f"/api/projects/{pid}/writing-stats")
        assert stats.status_code == 200, stats.text
        data = stats.json()
        assert data["project_id"] == pid
        assert data["today"] == TODAY.isoformat()
        assert data["daily_word_goal"] == 2000
        assert data["goal_customized"] is False
        assert data["today_words"] == 0
        assert data["today_versions"] == 0
        assert data["today_chapters"] == 0
        assert data["goal_met_today"] is False
        assert data["remaining_today"] == 2000
        assert data["progress_percent"] == 0
        assert data["streak_days"] == 0
        assert data["streak_includes_today"] is False
        assert data["writing_streak_days"] == 0
        assert data["range_days"] == 30
        assert data["range_start"] == day_offset(29).isoformat()
        assert data["range_end"] == TODAY.isoformat()
        assert data["range_total_words"] == 0
        assert data["range_average_words"] == 0
        assert data["range_active_days"] == 0
        assert data["range_met_days"] == 0
        assert data["range_versions"] == 0
        assert data["range_chapters"] == 0
        assert len(data["days"]) == 30
        assert all(day["words"] == 0 for day in data["days"])
        assert data["days"][-1]["is_today"] is True
        assert data["days"][-1]["weekday"] == WEEKDAY_LABELS[TODAY.weekday()]

        empty_overview = client.get(f"/api/projects/{empty_pid}/overview")
        assert empty_overview.status_code == 200, empty_overview.text
        empty_overview_data = empty_overview.json()
        assert empty_overview_data["writing"]["daily_word_goal"] == 2000
        assert empty_overview_data["writing"]["today_words"] == 0
        assert not any(todo["key"] == "daily_goal" for todo in empty_overview_data["todos"])

        # 参数校验与 404
        for bad_days in (6, 91, "abc"):
            bad = client.get(f"/api/projects/{pid}/writing-stats", params={"days": bad_days})
            assert bad.status_code == 422, (bad_days, bad.text)
        assert client.get(f"/api/projects/{pid}/writing-stats", params={"days": 7}).status_code == 200
        assert client.get(f"/api/projects/{pid}/writing-stats", params={"days": 90}).status_code == 200
        for bad_goal in (99, 100001, "abc", 1000.5):
            bad = client.put(
                f"/api/projects/{pid}/writing-goal",
                json={"daily_word_goal": bad_goal},
            )
            assert bad.status_code == 422, (bad_goal, bad.text)
        assert client.get("/api/projects/no-such-project/writing-stats").status_code == 404
        assert (
            client.put(
                "/api/projects/no-such-project/writing-goal",
                json={"daily_word_goal": 1000},
            ).status_code
            == 404
        )

        # 造多天历史：导入版本只作基线、删减不计负、蓝图版本忽略、AI 版本计入
        with Session(engine) as session:
            ch1 = Chapter(project_id=pid, chapter_no=1, title="雨夜来客", word_count=2300)
            ch2 = Chapter(project_id=pid, chapter_no=2, title="另一章", word_count=1700)
            ch3 = Chapter(project_id=pid, chapter_no=3, title="导入旧稿", word_count=5200)
            session.add_all([ch1, ch2, ch3])
            session.commit()
            for chapter in (ch1, ch2, ch3):
                session.refresh(chapter)

            add_version(session, ch3.id, 1, 5000, day_offset(5), source="import", label="稿件导入 v1")
            add_version(session, ch3.id, 2, 5200, day_offset(4), label="导入后补写")
            add_version(
                session,
                ch3.id,
                3,
                9999,
                TODAY,
                kind="blueprint",
                label="蓝图版本不应计入",
            )

            add_version(session, ch1.id, 1, 800, day_offset(3), label="三天前")
            add_version(session, ch1.id, 2, 1500, day_offset(2), label="两天前")
            add_version(
                session,
                ch1.id,
                3,
                1400,
                day_offset(1),
                hour=9,
                kind="ai_fixed",
                source="ai",
                label="删减版",
            )
            add_version(session, ch1.id, 4, 1800, day_offset(1), hour=21, label="昨夜晚版")
            add_version(
                session,
                ch1.id,
                5,
                2300,
                TODAY,
                hour=0,
                minute=30,
                kind="ai_generated",
                source="ai",
                label="今天凌晨生成",
            )

            add_version(session, ch2.id, 1, 500, day_offset(2))
            add_version(session, ch2.id, 2, 1400, day_offset(1))
            add_version(
                session,
                ch2.id,
                3,
                1500,
                TODAY,
                hour=8,
                kind="ai_generated",
                source="ai",
            )
            add_version(
                session,
                ch2.id,
                4,
                1700,
                TODAY,
                hour=9,
                kind="ai_fixed",
                source="ai",
            )

        # 默认目标 2000：今日 800（500+100+200），连续达标 0，连续写作 5 天
        first = client.get(f"/api/projects/{pid}/writing-stats", params={"days": 7})
        assert first.status_code == 200, first.text
        week = first.json()
        assert week["range_days"] == 7
        assert week["range_start"] == day_offset(6).isoformat()
        assert week["range_end"] == TODAY.isoformat()
        assert len(week["days"]) == 7
        assert week["daily_word_goal"] == 2000
        assert week["today_words"] == 800
        assert week["today_versions"] == 3
        assert week["today_chapters"] == 2
        assert week["goal_met_today"] is False
        assert week["remaining_today"] == 1200
        assert week["progress_percent"] == 40
        assert week["streak_days"] == 0
        assert week["streak_includes_today"] is False
        assert week["writing_streak_days"] == 5
        assert week["range_total_words"] == 4300
        assert week["range_average_words"] == 614
        assert week["range_active_days"] == 5
        assert week["range_met_days"] == 0
        assert week["range_versions"] == 10
        assert week["range_chapters"] == 3
        by_date = {day["date"]: day for day in week["days"]}
        assert [day["date"] for day in week["days"]] == sorted(by_date)
        assert by_date[day_offset(6).isoformat()]["words"] == 0
        assert by_date[day_offset(5).isoformat()]["words"] == 0  # 纯导入日不计码字
        assert by_date[day_offset(5).isoformat()]["versions"] == 0
        assert by_date[day_offset(4).isoformat()]["words"] == 200  # 只算导入后的增量
        assert by_date[day_offset(4).isoformat()]["versions"] == 1
        assert by_date[day_offset(4).isoformat()]["chapters"] == 1
        assert by_date[day_offset(3).isoformat()]["words"] == 800
        assert by_date[day_offset(2).isoformat()]["words"] == 1200
        assert by_date[day_offset(2).isoformat()]["versions"] == 2
        assert by_date[day_offset(2).isoformat()]["chapters"] == 2
        assert by_date[day_offset(1).isoformat()]["words"] == 1300
        assert by_date[day_offset(1).isoformat()]["versions"] == 3
        assert by_date[day_offset(1).isoformat()]["chapters"] == 2
        assert by_date[TODAY.isoformat()]["words"] == 800  # 凌晨 00:30 仍归今天
        assert by_date[TODAY.isoformat()]["versions"] == 3
        assert by_date[TODAY.isoformat()]["chapters"] == 2
        assert by_date[TODAY.isoformat()]["is_today"] is True
        assert by_date[TODAY.isoformat()]["weekday"] == WEEKDAY_LABELS[TODAY.weekday()]

        month = client.get(f"/api/projects/{pid}/writing-stats", params={"days": 30}).json()
        assert len(month["days"]) == 30
        assert month["range_total_words"] == 4300
        assert month["range_average_words"] == 143
        assert month["range_active_days"] == 5
        assert month["range_versions"] == 10
        assert month["range_chapters"] == 3

        # 改为 1000：近两天达标 2 天；今天 800/1000 还差 200
        goal_response = client.put(
            f"/api/projects/{pid}/writing-goal",
            json={"daily_word_goal": 1000},
        )
        assert goal_response.status_code == 200, goal_response.text
        goal_body = goal_response.json()
        assert goal_body["project_id"] == pid
        assert goal_body["daily_word_goal"] == 1000
        assert goal_body["updated_at"]

        stats_1000 = client.get(f"/api/projects/{pid}/writing-stats", params={"days": 7}).json()
        assert stats_1000["daily_word_goal"] == 1000
        assert stats_1000["goal_customized"] is True
        assert stats_1000["today_words"] == 800
        assert stats_1000["remaining_today"] == 200
        assert stats_1000["progress_percent"] == 80
        assert stats_1000["goal_met_today"] is False
        assert stats_1000["streak_days"] == 2
        assert stats_1000["streak_includes_today"] is False
        assert stats_1000["writing_streak_days"] == 5
        assert stats_1000["range_met_days"] == 2
        by_date = {day["date"]: day for day in stats_1000["days"]}
        assert by_date[day_offset(3).isoformat()]["goal_met"] is False
        assert by_date[day_offset(2).isoformat()]["goal_met"] is True
        assert by_date[day_offset(1).isoformat()]["goal_met"] is True
        assert by_date[TODAY.isoformat()]["goal_met"] is False

        # 总览融合：写作摘要 + 今日目标待办
        overview = client.get(f"/api/projects/{pid}/overview")
        assert overview.status_code == 200, overview.text
        overview_data = overview.json()
        writing = overview_data["writing"]
        assert writing["project_id"] == pid
        assert writing["daily_word_goal"] == 1000
        assert writing["today_words"] == 800
        assert writing["remaining_today"] == 200
        assert writing["streak_days"] == 2
        assert writing["streak_includes_today"] is False
        assert writing["writing_streak_days"] == 5
        todo = next(item for item in overview_data["todos"] if item["key"] == "daily_goal")
        assert todo["count"] == 1
        assert "还差 200 字" in todo["hint"]

        # 改为 800：今天刚好达标，连续 4 天（day-3 也是 800）；总览待办消失
        assert (
            client.put(
                f"/api/projects/{pid}/writing-goal",
                json={"daily_word_goal": 800},
            ).status_code
            == 200
        )
        stats_800 = client.get(f"/api/projects/{pid}/writing-stats").json()
        assert stats_800["goal_met_today"] is True
        assert stats_800["remaining_today"] == 0
        assert stats_800["progress_percent"] == 100
        assert stats_800["streak_days"] == 4
        assert stats_800["streak_includes_today"] is True
        assert stats_800["writing_streak_days"] == 5
        overview_met = client.get(f"/api/projects/{pid}/overview").json()
        assert overview_met["writing"]["goal_met_today"] is True
        assert not any(item["key"] == "daily_goal" for item in overview_met["todos"])

        # 改为 500：连续 4 天达标，近 7 天 4 天达标（day-4 的 200 不达标）
        assert (
            client.put(
                f"/api/projects/{pid}/writing-goal",
                json={"daily_word_goal": 500},
            ).status_code
            == 200
        )
        stats_500 = client.get(f"/api/projects/{pid}/writing-stats", params={"days": 7}).json()
        assert stats_500["streak_days"] == 4
        assert stats_500["streak_includes_today"] is True
        assert stats_500["range_met_days"] == 4

        # 目标表每个项目只保留一条记录
        with Session(engine) as session:
            goals = session.exec(select(WritingGoal).where(WritingGoal.project_id == pid)).all()
            assert len(goals) == 1
            assert goals[0].daily_word_goal == 500

        # JSON 备份包含每日目标，导入后保留目标与统计结果
        exported = client.get(f"/api/projects/{pid}/export?format=json")
        assert exported.status_code == 200, exported.text
        payload = exported.json()
        assert len(payload["writing_goals"]) == 1
        assert payload["writing_goals"][0]["daily_word_goal"] == 500

        imported = client.post(
            "/api/projects/import",
            files={"file": ("stats-backup.json", json.dumps(payload).encode("utf-8"), "application/json")},
        )
        assert imported.status_code == 201, imported.text
        imported_body = imported.json()
        assert imported_body["counts"]["writing_goals"] == 1
        new_pid = imported_body["project"]["id"]
        imported_stats = client.get(
            f"/api/projects/{new_pid}/writing-stats", params={"days": 7}
        )
        assert imported_stats.status_code == 200, imported_stats.text
        new_stats = imported_stats.json()
        assert new_stats["project_id"] == new_pid
        assert new_stats["daily_word_goal"] == 500
        assert new_stats["goal_customized"] is True
        assert new_stats["today_words"] == 800
        assert new_stats["streak_days"] == 4
        assert new_stats["range_total_words"] == 4300
        assert new_stats["range_versions"] == 10
        assert new_stats["range_chapters"] == 3
        new_overview = client.get(f"/api/projects/{new_pid}/overview").json()
        assert new_overview["writing"]["daily_word_goal"] == 500
        assert new_overview["writing"]["goal_met_today"] is True
        assert not any(item["key"] == "daily_goal" for item in new_overview["todos"])

        # 旧备份没有 writing_goals 字段也能导入，回退默认目标
        legacy_payload = json.loads(json.dumps(payload))
        legacy_payload.pop("writing_goals", None)
        legacy_import = client.post(
            "/api/projects/import",
            files={"file": ("legacy.json", json.dumps(legacy_payload).encode("utf-8"), "application/json")},
        )
        assert legacy_import.status_code == 201, legacy_import.text
        legacy_pid = legacy_import.json()["project"]["id"]
        legacy_stats = client.get(f"/api/projects/{legacy_pid}/writing-stats").json()
        assert legacy_stats["daily_word_goal"] == 2000
        assert legacy_stats["goal_customized"] is False

    print("WRITING_STATS_FLOW_OK")


if __name__ == "__main__":
    main()