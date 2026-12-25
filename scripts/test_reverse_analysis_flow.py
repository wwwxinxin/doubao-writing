"""AI 反向拆书分析冒烟测试：临时 SQLite + 模拟模型，不访问真实供应商。"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_reverse_analysis_smoke.db"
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
from app.models import Chapter, Project, ReverseAnalysisReport  # noqa: E402
from app.services.export_service import build_full_export  # noqa: E402
from app.services.import_service import import_full_export  # noqa: E402


async def fake_chat(messages, **kwargs):
    prompt = "\n".join(str(item.get("content") or "") for item in messages)
    assert "废弃地铁站" in prompt
    assert "第 1 章回顾" in prompt
    return (
        "# 《拆书测试小说》反向拆书报告\n\n## 一、主线\n林默进入废弃地铁站。",
        {"prompt_tokens": 321, "completion_tokens": 88, "total_tokens": 409},
    )


def main() -> None:
    SQLModel.metadata.create_all(engine)

    with TestClient(app) as client:
        with Session(engine) as session:
            empty_project = Project(title="空资料项目")
            ready_project = Project(title="拆书测试小说", genre="悬疑")
            session.add(empty_project)
            session.add(ready_project)
            session.flush()

            chapter = Chapter(
                project_id=ready_project.id,
                chapter_no=1,
                title="废弃地铁站",
                status="draft",
                word_count=1200,
                summary="林默收到线索后前往废弃地铁站。",
                recap="第 1 章回顾：林默进入废弃地铁站，发现第一条规则。",
            )
            session.add(chapter)
            session.commit()
            empty_id = empty_project.id
            ready_id = ready_project.id

        response = client.post(f"/api/projects/{empty_id}/reverse-analysis/generate")
        assert response.status_code == 400, response.text
        assert "暂无可分析资料" in response.json()["detail"]

        missing = client.post("/api/projects/not-exists/reverse-analysis/generate")
        assert missing.status_code == 404

        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            response = client.post(f"/api/projects/{ready_id}/reverse-analysis/generate")

        assert response.status_code == 200, response.text
        data = response.json()
        assert "反向拆书报告" in data["markdown"]
        assert data["prompt_version"] == "reverse_analysis_v1"
        assert data["stats"]["chapter_count"] == 1
        assert data["stats"]["recap_count"] == 1
        assert data["usage"]["total_tokens"] == 409
        assert data["title"]
        report_id = data["id"]

        listing = client.get(f"/api/projects/{ready_id}/reverse-analysis/reports")
        assert listing.status_code == 200, listing.text
        summaries = listing.json()
        assert len(summaries) == 1
        assert summaries[0]["id"] == report_id
        assert summaries[0]["title"] == data["title"]
        assert "markdown" not in summaries[0]

        renamed = client.patch(
            f"/api/projects/{ready_id}/reverse-analysis/reports/{report_id}",
            json={"title": "主线结构分析 v1"},
        )
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["title"] == "主线结构分析 v1"

        invalid_name = client.patch(
            f"/api/projects/{ready_id}/reverse-analysis/reports/{report_id}",
            json={"title": "   "},
        )
        assert invalid_name.status_code == 422

        detail = client.get(
            f"/api/projects/{ready_id}/reverse-analysis/reports/{report_id}"
        )
        assert detail.status_code == 200, detail.text
        assert detail.json()["title"] == "主线结构分析 v1"
        assert "反向拆书报告" in detail.json()["markdown"]

        with Session(engine) as session:
            project = session.get(Project, ready_id)
            backup = build_full_export(session, project)
            assert len(backup["reverse_analysis_reports"]) == 1

            imported = import_full_export(session, backup)
            assert imported["counts"]["reverse_analysis_reports"] == 1
            imported_report = session.exec(
                select(ReverseAnalysisReport).where(
                    ReverseAnalysisReport.project_id == imported["project"].id
                )
            ).one()
            assert "废弃地铁站" in imported_report.content_md
            assert imported_report.title == "主线结构分析 v1"
            assert imported_report.prompt_version == "reverse_analysis_v1"

        deleted = client.delete(
            f"/api/projects/{ready_id}/reverse-analysis/reports/{report_id}"
        )
        assert deleted.status_code == 204, deleted.text
        after_delete = client.get(f"/api/projects/{ready_id}/reverse-analysis/reports")
        assert after_delete.json() == []

    print("reverse analysis flow smoke test passed")


if __name__ == "__main__":
    main()
