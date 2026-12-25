"""批量事实提取冒烟测试：临时 SQLite + 模拟模型，不访问真实供应商。"""

from __future__ import annotations

import asyncio
import hashlib
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_fact_batch_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from sqlmodel import SQLModel  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Chapter,
    ChapterVersion,
    FactEvent,
    Job,
    JobEvent,
    Project,
)
from app.services import fact_batch_service, job_service  # noqa: E402


def make_content(chapter_no: int) -> str:
    return f"第{chapter_no}章正文：林默在规则空间中记录第{chapter_no}条线索。"


def fact_response(chapter_no: int) -> dict:
    return {
        "events": [
            {
                "event_type": "state_change",
                "entity_type": "goal",
                "entity_name": "林默",
                "content": f"第{chapter_no}章中，林默确认线索{chapter_no}指向废弃地铁站。",
                "confidence": 0.9,
            }
        ]
    }


async def fake_chat(messages, **kwargs):
    prompt = "\n".join(str(item.get("content") or "") for item in messages)
    for chapter_no in (1, 2, 3):
        if f"第{chapter_no}章正文" in prompt:
            if chapter_no == 2:
                raise RuntimeError("模拟第二章模型失败")
            import json

            return json.dumps(fact_response(chapter_no), ensure_ascii=False), {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "total_tokens": 150,
            }
    raise AssertionError("未识别到测试章节正文")


def setup_data() -> tuple[str, list[str]]:
    with Session(engine) as session:
        project = Project(title="批量事实测试小说")
        session.add(project)
        session.flush()

        chapter_ids: list[str] = []
        for chapter_no in range(1, 4):
            chapter = Chapter(
                project_id=project.id,
                chapter_no=chapter_no,
                title=f"第{chapter_no}章",
                status="draft",
                word_count=100,
                summary=f"第{chapter_no}章规划摘要",
                recap=f"第{chapter_no}章回顾",
            )
            session.add(chapter)
            session.flush()

            content = make_content(chapter_no)
            version = ChapterVersion(
                chapter_id=chapter.id,
                version_no=1,
                kind="ai_generated",
                label="AI 正文",
                content_md=content,
                content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                source="ai",
            )
            session.add(version)
            chapter.current_version_id = version.id
            session.add(chapter)
            chapter_ids.append(chapter.id)

        session.commit()
        return project.id, chapter_ids


def job_result(job_id: str) -> tuple[str, dict]:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None
        import json

        return job.status, json.loads(job.result_json or "{}")


def fact_count(chapter_id: str) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(FactEvent).where(FactEvent.chapter_id == chapter_id)
            ).all()
        )


def done_event_data(job_id: str) -> dict:
    import json

    with Session(engine) as session:
        event = session.exec(
            select(JobEvent)
            .where(JobEvent.job_id == job_id, JobEvent.event_type == "done")
            .order_by(JobEvent.sequence.desc())
        ).first()
        assert event is not None
        return json.loads(event.data_json or "{}")


async def run_job(project_id: str, *, overwrite: bool = False) -> str:
    with Session(engine) as session:
        job = job_service.create_job(
            session,
            project_id=project_id,
            job_type=fact_batch_service.BATCH_FACT_JOB_TYPE,
            input_data={"overwrite": overwrite, "limit": 100},
            max_attempts=1,
        )
        job_id = job.id

    with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
        await fact_batch_service.run_batch_fact_job(job_id)
    return job_id


def main() -> None:
    SQLModel.metadata.create_all(engine)
    project_id, chapter_ids = setup_data()

    # HTTP 层：不存在项目返回 404。
    with TestClient(app) as client:
        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            response = client.post(
                f"/api/projects/{project_id}/facts/extract-batch?limit=10"
            )
        # 后台任务会随 TestClient 响应执行完毕；这里只验证路由可用，终态在下面服务层断言。
        assert response.status_code == 202, response.text
        first_job_id = response.json()["id"]

        status, result = job_result(first_job_id)
        assert status == "succeeded", (status, result)
        assert result["total"] == 3, result
        assert result["succeeded"] == 2, result
        assert result["failed"] == 1, result
        assert result["created_facts"] == 2, result
        assert fact_count(chapter_ids[0]) == 1
        assert fact_count(chapter_ids[1]) == 0
        assert fact_count(chapter_ids[2]) == 1

        export_response = client.get(
            f"/api/projects/{project_id}/facts/export"
        )
        assert export_response.status_code == 200, export_response.text
        assert "事实账本" in export_response.text
        assert "状态变化" in export_response.text
        assert "线索1指向废弃地铁站" in export_response.text
        assert "attachment" in export_response.headers.get("content-disposition", "")

        filtered_response = client.get(
            f"/api/projects/{project_id}/facts/export?status=confirmed"
        )
        assert filtered_response.status_code == 200
        assert "暂无符合条件的事实记录" in filtered_response.text

        invalid_response = client.get(
            f"/api/projects/{project_id}/facts/export?status=bad"
        )
        assert invalid_response.status_code == 422

        proposed_facts = client.get(
            f"/api/projects/{project_id}/facts?status=proposed"
        ).json()
        assert len(proposed_facts) == 2
        for fact in proposed_facts:
            confirm_response = client.post(f"/api/facts/{fact['id']}/confirm")
            assert confirm_response.status_code == 200, confirm_response.text

        overview_response = client.get(
            f"/api/projects/{project_id}/continuity/overview"
        )
        assert overview_response.status_code == 200, overview_response.text
        overview = overview_response.json()
        timeline = overview["timeline"]
        assert [item["chapter_no"] for item in timeline] == [3, 1], timeline
        assert all(item["chapter_title"] for item in timeline)
        assert all(item["event_type"] == "state_change" for item in timeline)

        reverse_response = client.get(
            f"/api/projects/{project_id}/reverse-analysis/export"
        )
        assert reverse_response.status_code == 200, reverse_response.text
        reverse_text = reverse_response.text
        assert "反向拆书资料包" in reverse_text
        assert "第1章规划摘要" in reverse_text
        assert "第3章回顾" in reverse_text
        assert "实体当前状态" in reverse_text
        assert "线索3指向废弃地铁站" in reverse_text
        assert "attachment" in reverse_response.headers.get("content-disposition", "")

        missing_reverse_response = client.get(
            "/api/projects/not-exist/reverse-analysis/export"
        )
        assert missing_reverse_response.status_code == 404

        # 已有运行中任务时返回 409。
        with Session(engine) as session:
            blocking = job_service.create_job(
                session,
                project_id=project_id,
                job_type=fact_batch_service.BATCH_FACT_JOB_TYPE,
                input_data={},
            )
            blocking_id = blocking.id
            job_service.mark_running(session, blocking, "阻塞测试")

        conflict = client.post(
            f"/api/projects/{project_id}/facts/extract-batch",
        )
        assert conflict.status_code == 409, conflict.text

        with Session(engine) as session:
            blocking_job = session.get(Job, blocking_id)
            job_service.mark_cancelled(session, blocking_job, "测试清理")

    # 默认跳过已有 AI 事实章节；失败且未产生事实的第二章允许重试。
    second_job_id = asyncio.run(run_job(project_id, overwrite=False))
    status, result = job_result(second_job_id)
    assert status == "succeeded", (status, result)
    assert result["total"] == 1, result
    assert result["succeeded"] == 0, result
    assert result["failed"] == 1, result
    assert result["skipped_existing"] == 2, result

    # 覆盖模式重新扫描三章；第二章仍失败，但不影响其他章节。
    third_job_id = asyncio.run(run_job(project_id, overwrite=True))
    status, result = job_result(third_job_id)
    assert status == "succeeded", (status, result)
    assert result["total"] == 3, result
    assert result["succeeded"] == 2, result
    assert result["failed"] == 1, result

    # 取消标记在章节边界生效。
    async def cancelled_run() -> str:
        with Session(engine) as session:
            job = job_service.create_job(
                session,
                project_id=project_id,
                job_type=fact_batch_service.BATCH_FACT_JOB_TYPE,
                input_data={"overwrite": True, "limit": 100},
                max_attempts=1,
            )
            job_id = job.id

        class SetEvent:
            def is_set(self) -> bool:
                return True

        with (
            patch(
                "app.services.fact_batch_service.job_control.register",
                return_value=SetEvent(),
            ),
            patch("app.services.fact_batch_service.job_control.unregister"),
            patch("app.llm.gateway.llm_gateway.chat", new=fake_chat),
        ):
            await fact_batch_service.run_batch_fact_job(job_id)
        return job_id

    cancelled_job_id = asyncio.run(cancelled_run())
    status, result = job_result(cancelled_job_id)
    done_data = done_event_data(cancelled_job_id)
    assert status == "cancelled", (status, result)
    assert done_data["cancelled"] is True, done_data
    assert done_data["succeeded"] == 0, done_data

    print("test_fact_batch_flow passed")


if __name__ == "__main__":
    main()
