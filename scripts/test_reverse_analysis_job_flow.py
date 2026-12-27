"""AI 拆书后台任务冒烟测试：临时 SQLite + 模拟模型，不访问真实模型。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_reverse_job_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, SQLModel, select  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, Job, ModelTrace, Project, ReverseAnalysisReport  # noqa: E402
from app.services import job_control, job_service, reverse_analysis_service  # noqa: E402


async def fake_chat(messages, **kwargs):
    prompt = "\n".join(str(item.get("content") or "") for item in messages)
    assert "废弃地铁站" in prompt
    return (
        "# 《后台拆书》反向拆书报告\n\n## 主线\n林默进入废弃地铁站。\n",
        {"prompt_tokens": 200, "completion_tokens": 60, "total_tokens": 260},
    )


async def blocking_chat(messages, **kwargs):
    raise RuntimeError("不应真正调用模型之外的分支")


def main() -> None:
    SQLModel.metadata.create_all(engine)
    with TestClient(app) as client:
        with Session(engine) as session:
            project = Project(title="后台拆书", genre="悬疑")
            session.add(project)
            session.flush()
            session.add(
                Chapter(
                    project_id=project.id,
                    chapter_no=1,
                    title="废弃地铁站",
                    status="draft",
                    summary="林默进入废弃地铁站。",
                    recap="第 1 章回顾：林默进入废弃地铁站。",
                )
            )
            session.commit()
            pid = project.id

        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            response = client.post(f"/api/projects/{pid}/reverse-analysis/jobs")
            assert response.status_code == 202, response.text
            job_id = response.json()["id"]

            status = client.get(f"/api/jobs/{job_id}")
            assert status.status_code == 200, status.text
            job = status.json()
            assert job["job_type"] == "reverse_analysis_generate", job
            assert job["status"] == "succeeded", job
            import json

            result = json.loads(job.get("result_json") or "{}")
            assert result.get("report_id"), job
            assert result.get("cancelled") is False

            paged = client.get(f"/api/projects/{pid}/reverse-analysis/reports/paged").json()
            assert paged["total"] == 1 and paged["items"][0]["id"] == result["report_id"]
            events = client.get(f"/api/jobs/{job_id}/event-records").json()
            event_names = [item.get("event_type") for item in events]
            assert "start" in event_names and "done" in event_names, event_names
            assert "progress" in event_names, event_names

        # 再次发起任务，模拟已取消状态：排队阶段取消 -> 直接取消不生成报告
        with Session(engine) as session:
            new_job = job_service.create_job(
                session,
                project_id=pid,
                job_type=reverse_analysis_service.REVERSE_ANALYSIS_JOB_TYPE,
                input_data={},
                max_attempts=1,
            )
            job_id2 = new_job.id
        cancel_res = client.post(f"/api/jobs/{job_id2}/cancel")
        assert cancel_res.status_code == 200, cancel_res.text
        assert cancel_res.json()["status"] == "cancelled", cancel_res.json()
        with patch("app.llm.gateway.llm_gateway.chat", new=blocking_chat):
            import asyncio

            asyncio.run(reverse_analysis_service.run_reverse_analysis_job(job_id2))
        with Session(engine) as session:
            cancelled_job = session.get(Job, job_id2)
            assert cancelled_job.status == "cancelled", cancelled_job.status
            assert session.exec(
                select(ReverseAnalysisReport).where(ReverseAnalysisReport.project_id == pid)
            ).all().__len__() == 1
            traces = session.exec(
                select(ModelTrace).where(ModelTrace.project_id == pid)
            ).all()
            statuses = [trace.status for trace in traces]
            assert "success" in statuses, statuses

    print("REVERSE_ANALYSIS_JOB_FLOW_OK")


if __name__ == "__main__":
    main()