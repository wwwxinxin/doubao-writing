"""自动修复最后一轮变差后的较优版本回退保护测试（临时库，不访问真实模型）。"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_auto_fix_rollback_smoke.db"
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
from sqlmodel import Session, select  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, ChapterReview, ChapterVersion, Project  # noqa: E402
from app.services import auto_fix_service, draft_service, review_service  # noqa: E402

BLUEPRINT = {
    "chapter_no": 1,
    "title": "回退测试",
    "summary": "验证自动修复回退保护",
    "target_word_count": [100, 10000],
    "scenes": [{"scene_no": 1, "location": "钟楼", "goal": "测试"}],
}

FIX_ONE = "第一版修复稿。" + "甲" * 300
FIX_TWO = "第二版修复稿。" + "乙" * 300


def make_review_payload(call_no: int) -> dict:
    if call_no == 1:
        return {
            "score": 76,
            "passed": False,
            "summary": "首轮问题",
            "issues": [
                {
                    "severity": "major",
                    "category": "continuity",
                    "description": "开场重复上一章结尾",
                    "evidence": "正文重复",
                    "suggestion": "删去重复开头",
                }
            ],
        }
    if call_no == 2:
        return {
            "score": 80,
            "passed": False,
            "summary": "第二轮已有改善",
            "issues": [
                {
                    "severity": "major",
                    "category": "continuity",
                    "description": "空间转场缺少必要过渡",
                    "evidence": "场景跳切",
                    "suggestion": "补一句转场",
                }
            ],
        }
    return {
        "score": 65,
        "passed": False,
        "summary": "最后一轮明显变差",
        "issues": [
            {
                "severity": "major",
                "category": "continuity",
                "description": "重复上一章结尾",
                "evidence": "时间线倒错",
                "suggestion": "删除重置段落",
            },
            {
                "severity": "major",
                "category": "blueprint",
                "description": "章末钩子未落实",
                "evidence": "缺少受困场景",
                "suggestion": "补回章末钩子",
            },
        ],
    }


async def fake_stream(messages, **kwargs):
    user = messages[-1]["content"]
    text = FIX_TWO if "空间转场缺少必要过渡" in user else FIX_ONE
    for i in range(0, len(text), 120):
        yield text[i : i + 120]


def main() -> None:
    assert auto_fix_service._should_restore_best_attempt(
        {"blocking": 1, "score": 80, "version_id": "best"},
        current_blocking=2,
        current_score=70,
        current_version_id="worse",
    )
    assert not auto_fix_service._should_restore_best_attempt(
        {"blocking": 1, "score": 80, "version_id": "best"},
        current_blocking=1,
        current_score=82,
        current_version_id="worse",
    )
    assert not auto_fix_service._should_restore_best_attempt(
        {"blocking": 1, "score": 80, "version_id": "same"},
        current_blocking=2,
        current_score=70,
        current_version_id="same",
    )

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        with Session(engine) as session:
            project = Project(title="回退保护测试", genre="悬疑")
            session.add(project)
            session.commit()
            session.refresh(project)
            chapter = Chapter(
                project_id=project.id,
                chapter_no=1,
                title="回退测试",
                target_words=1000,
                blueprint_status="approved",
            )
            session.add(chapter)
            session.commit()
            session.refresh(chapter)
            draft_service.save_generated_content(
                session,
                chapter,
                "原始正文。" + "灯" * 300,
                kind="ai_generated",
                label_prefix="AI 正文",
                generator="draft_agent",
                prompt_version="draft_v2",
                model_name="mock-model",
            )
            session.refresh(chapter)
            chapter_id = chapter.id
            project_id = project.id

        review_calls = {"count": 0}

        async def fake_chat(messages, **kwargs):
            system = messages[0]["content"]
            if "审稿" in system:
                review_calls["count"] += 1
                data = make_review_payload(review_calls["count"])
                return json.dumps(data, ensure_ascii=False), {
                    "prompt_tokens": 100,
                    "completion_tokens": 80,
                }
            raise AssertionError(f"unexpected chat call: {system[:40]}")

        events: list[tuple[str, dict]] = []

        async def run_loop() -> None:
            async for event, data in auto_fix_service.run_auto_fix_loop(
                chapter_id=chapter_id,
                project_id=project_id,
                blueprint=BLUEPRINT,
                blueprint_version_id=None,
                l1_markdown="L1",
                l2_markdown="L2",
                max_fix_rounds=2,
                fix_scope="blocker_major",
            ):
                events.append((event, data))

        with patch.object(auto_fix_service.llm_gateway, "chat", fake_chat), patch.object(
            auto_fix_service.llm_gateway, "chat_stream", fake_stream
        ):
            asyncio.run(run_loop())

        names = [name for name, _ in events]
        assert "error" not in names, dict(events).get("error")
        assert "fix_saved" in names, names
        done = next(data for name, data in events if name == "done")
        assert done["reason"] == "max_fix_rounds_reached", done
        assert done["reverted"] is True, done
        assert done["fix_count"] == 2, done
        assert done["version_no"] == 2, done
        assert done["reverted_to_version_no"] == 2, done
        assert done["reverted_from_version_no"] == 3, done
        assert done["reverted_to_round_no"] == 2, done
        assert done["review"]["score"] == 80, done["review"]
        assert done["unresolved_blocking_count"] == 1, done
        assert "已自动回退到第 2 轮审稿对应的第 2 版" in done["message"], done

        with Session(engine) as session:
            chapter = session.get(Chapter, chapter_id)
            versions = session.exec(
                select(ChapterVersion)
                .where(ChapterVersion.chapter_id == chapter_id)
                .order_by(ChapterVersion.version_no)
            ).all()
            assert len(versions) == 3, [v.version_no for v in versions]
            assert versions[1].content_md == FIX_ONE
            assert versions[2].content_md == FIX_TWO
            assert chapter.current_version_id == versions[1].id
            assert chapter.word_count == len(FIX_ONE)
            current = review_service.get_current_content_version(session, chapter)
            assert current is not None and current.id == versions[1].id
            reviews = session.exec(
                select(ChapterReview)
                .where(ChapterReview.chapter_id == chapter_id)
                .order_by(ChapterReview.round_no)
            ).all()
            assert len(reviews) == 3

        content = client.get(f"/api/chapters/{chapter_id}/content").json()
        assert content["content_md"] == FIX_ONE, content
        print("AUTO_FIX_ROLLBACK_OK")


if __name__ == "__main__":
    main()