"""正文篇幅硬约束与本地超长前置检查测试（临时库，不访问真实模型）。"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_length_control_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"
os.environ["OPENAI_API_KEY"] = "test-key"
os.environ["OPENAI_BASE_URL"] = "http://127.0.0.1:9/v1"
os.environ["DEFAULT_MODEL"] = "mock-model"

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app.agents.draft_agent import DraftAgent  # noqa: E402
from app.agents.review_agent import ReviewAgent  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, Project  # noqa: E402
from app.services import precheck_service, review_service  # noqa: E402

BLUEPRINT = {
    "chapter_no": 1,
    "title": "停摆的旧钟",
    "summary": "测试篇幅控制",
    "target_word_count": [900, 1200],
    "scenes": [{"scene_no": 1, "location": "钟楼", "goal": "发现名单"}],
}


def main() -> None:
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        with Session(engine) as session:
            project = Project(title="篇幅控制测试", genre="悬疑")
            session.add(project)
            session.commit()
            session.refresh(project)
            chapter = Chapter(
                project_id=project.id,
                chapter_no=1,
                title="停摆的旧钟",
                target_words=1000,
            )
            session.add(chapter)
            session.commit()
            session.refresh(chapter)

            # 1) 正文生成提示词包含蓝图字数区间硬约束。
            draft_messages = DraftAgent.build_messages(
                project=project,
                chapter=chapter,
                blueprint=BLUEPRINT,
                l1_markdown="L1",
                l2_markdown="L2",
            )
            draft_user = draft_messages[-1]["content"]
            assert "【篇幅硬约束】" in draft_user
            assert "900–1200" in draft_user
            assert "绝对不得超过 1200 字" in draft_user

            # 2) 修复提示词包含字数硬约束和当前正文估算字数。
            draft_text = "灯" * 1400
            fix_messages = ReviewAgent.build_fix_messages(
                project=project,
                chapter=chapter,
                draft=draft_text,
                blueprint=BLUEPRINT,
                review={"score": 70, "passed": False, "issues": []},
            )
            fix_user = fix_messages[-1]["content"]
            assert "【篇幅硬约束】" in fix_user
            assert "900–1200" in fix_user
            assert "当前正文约 1400 字" in fix_user

            # 2.5) 超长兜底压缩提示词包含“只删减不新增”和需删减字数。
            compress_messages = ReviewAgent.build_compress_messages(
                project=project,
                chapter=chapter,
                draft="灯" * 1500,
                blueprint=BLUEPRINT,
            )
            compress_user = compress_messages[-1]["content"]
            assert "积极压缩" in compress_user
            assert "不新增任何情节" in compress_user
            assert "绝对不得超过 1200 字" in compress_user
            assert "目标为 900–1155 字" in compress_user
            assert "当前待压缩正文约 1500 字" in compress_user
            assert "至少需要再删减约 345 字" in compress_user
            assert "不得新增蓝图之外的情节" in compress_messages[0]["content"]

            # 2.6) 审稿提示词注入程序实测字数；模型凭感觉误判篇幅时以实测值为准校正。
            review_messages = ReviewAgent.build_review_messages(
                project=project,
                chapter=chapter,
                draft="灯" * 1000,
                blueprint=BLUEPRINT,
                l1_markdown="L1",
                l2_markdown="L2",
            )
            assert "正文实测字数：1000 字" in review_messages[-1]["content"]
            false_length_review = {
                "score": 88,
                "passed": False,
                "summary": "篇幅明显超过目标",
                "issues": [
                    {
                        "severity": "major",
                        "category": "blueprint",
                        "description": "正文篇幅明显超过本章规定的 900—1200 字，内容冗长需要压缩。",
                        "evidence": "正文约 1600 字，超过 900—1200 字",
                        "suggestion": "压缩到 1200 字以内",
                    },
                    {
                        "severity": "major",
                        "category": "continuity",
                        "description": "主角的伤情前后不一致，需要补出脱困过程。",
                        "evidence": "上一章脚踝受伤，本章正常奔跑",
                        "suggestion": "补写处理伤口的段落",
                    },
                ],
            }
            reconciled = review_service.reconcile_length_issues(
                false_length_review, "灯" * 1000, (900, 1200)
            )
            assert reconciled["passed"] is False  # 仍有真实的 continuity major
            assert len(reconciled["issues"]) == 1
            assert reconciled["issues"][0]["category"] == "continuity"
            assert "已移除 1 条与实测不符的篇幅超限判断" in reconciled["summary"]

            only_false_length = {
                "score": 88,
                "passed": False,
                "summary": "篇幅超长",
                "issues": [
                    {
                        "severity": "major",
                        "category": "blueprint",
                        "description": "正文篇幅明显超过 900—1200 字的目标，需要压缩。",
                        "evidence": "显得冗长",
                        "suggestion": "压缩",
                    }
                ],
            }
            reconciled_pass = review_service.reconcile_length_issues(
                only_false_length, "灯" * 1000, (900, 1200)
            )
            assert reconciled_pass["issues"] == []
            assert reconciled_pass["passed"] is True

            slight_reconciled = review_service.reconcile_length_issues(
                {**only_false_length, "score": 85, "passed": False},
                "灯" * 1250,
                (900, 1200),
            )
            assert len(slight_reconciled["issues"]) == 1
            assert slight_reconciled["issues"][0]["severity"] == "minor"
            assert slight_reconciled["passed"] is True  # 轻微超限仅 minor
            assert "超幅≤10%" in slight_reconciled["summary"]

            keep_major = review_service.reconcile_length_issues(
                {**only_false_length, "score": 78, "passed": False},
                "灯" * 1400,
                (900, 1200),
            )
            assert keep_major["issues"][0]["severity"] == "major"
            assert keep_major["passed"] is False

            # 3) 明显超长：本地前置检查给出 major，合并后直接阻断通过。
            over = precheck_service.run_prechecks(
                session, project, chapter, "灯" * 1400, BLUEPRINT
            )
            over_codes = {issue["code"]: issue for issue in over["issues"]}
            assert "word_count_over_limit" in over_codes, over_codes
            assert over_codes["word_count_over_limit"]["severity"] == "major"
            assert over["stats"]["length"]["word_count"] == 1400
            merged = review_service.merge_precheck_issues(
                {"score": 90, "passed": True, "issues": [], "summary": "通过"},
                over["issues"],
            )
            assert merged["passed"] is False

            # 4) 轻微超长：仅 minor，不阻断通过；不超长时无问题。
            slight = "灯" * 1250
            slight_result = precheck_service.run_prechecks(
                session, project, chapter, slight, BLUEPRINT
            )
            slight_codes = {issue["code"]: issue for issue in slight_result["issues"]}
            assert slight_codes.get("word_count_over_limit", {}).get("severity") == "minor"
            normal = "灯" * 1000
            normal_result = precheck_service.run_prechecks(
                session, project, chapter, normal, BLUEPRINT
            )
            assert "word_count_over_limit" not in {i["code"] for i in normal_result["issues"]}

            # 5) 蓝图未提供目标区间时不启用长度检查。
            no_bounds = precheck_service.run_prechecks(
                session,
                project,
                chapter,
                "灯" * 5000,
                {"chapter_no": 1, "title": "无区间", "summary": "测试"},
            )
            assert "word_count_over_limit" not in {i["code"] for i in no_bounds["issues"]}

        print("LENGTH_CONTROL_FLOW_OK")


if __name__ == "__main__":
    main()