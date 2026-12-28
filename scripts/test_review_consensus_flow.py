"""审稿一致性加固验收测试：接近通过线的二次复判。"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_review_consensus_flow_smoke.db"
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
from app.llm.gateway import llm_gateway  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, ModelTrace, Project  # noqa: E402
from app.services import (  # noqa: E402
    auto_fix_service,
    draft_service,
    generation_settings_service,
    review_consensus_service,
    review_service,
)
from app.services.auto_fix_service import _run_review  # noqa: E402

BLUEPRINT = {
    "chapter_no": 1,
    "title": "旧钟",
    "pov": "第三人称",
    "target_word_count": [30, 10000],
    "scenes": [{"scene_no": 1, "location": "钟楼", "goal": "试探"}],
}
DRAFT = "钟楼里很安静。" * 30


def major_issue(text: str = "对白略显生硬") -> dict[str, Any]:
    return {
        "severity": "major",
        "category": "prose",
        "description": text,
        "evidence": "原文对白",
        "suggestion": "润色对白",
    }


def minor_issue() -> dict[str, Any]:
    return {
        "severity": "minor",
        "category": "prose",
        "description": "可选的措辞优化",
        "evidence": "原文",
        "suggestion": "微调",
    }


def review_payload(score: int, passed: bool, issues: list[dict[str, Any]], summary: str) -> str:
    return json.dumps(
        {"score": score, "passed": passed, "summary": summary, "issues": issues},
        ensure_ascii=False,
    )


def seed(session: Session) -> tuple[Project, Chapter]:
    project = Project(title="复判测试", genre="悬疑")
    session.add(project)
    session.commit()
    session.refresh(project)
    chapter = Chapter(
        project_id=project.id,
        chapter_no=1,
        title="旧钟",
        target_words=1000,
        summary="",
        blueprint_status="approved",
        blueprint_json=json.dumps(BLUEPRINT, ensure_ascii=False),
    )
    session.add(chapter)
    session.commit()
    session.refresh(chapter)
    draft_service.save_generated_content(
        session,
        chapter,
        DRAFT,
        kind="ai_generated",
        label_prefix="AI 正文",
        generator="draft_agent",
        prompt_version="draft_v4",
        model_name="mock-model",
    )
    session.refresh(chapter)
    return project, chapter


def test_trigger_boundaries() -> None:
    one_major = {"score": 75, "passed": False, "issues": [major_issue()]}
    assert review_service.should_consensus_recheck(one_major, []) is True
    assert review_service.should_consensus_recheck({**one_major, "score": 74}, []) is False
    assert review_service.should_consensus_recheck({**one_major, "passed": True}, []) is False
    assert review_service.should_consensus_recheck(
        {**one_major, "issues": [major_issue(), major_issue("第二处")]}, []
    ) is False
    assert review_service.should_consensus_recheck(
        {"score": 82, "passed": False, "issues": [major_issue(), minor_issue()]}, []
    ) is True
    assert review_service.should_consensus_recheck(
        {"score": 82, "passed": False, "issues": [minor_issue()]}, []
    ) is False
    assert review_service.should_consensus_recheck(one_major, [major_issue("预检问题")]) is False
    blocker = {**major_issue("硬伤"), "severity": "blocker"}
    assert review_service.should_consensus_recheck(
        {"score": 80, "passed": False, "issues": [blocker]}, []
    ) is True


async def run_review_sequence(
    session: Session,
    project: Project,
    chapter: Chapter,
    chat_impl,
) -> tuple[Any, dict[str, Any], list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    async def fake_chat(messages, **kwargs):
        calls.append({"messages": messages, **kwargs})
        return await chat_impl(len(calls), messages, kwargs)

    def fake_precheck(*args, **kwargs):
        return {"issues": [], "stats": {"skipped": True}}

    with (
        patch.object(llm_gateway, "chat", new=fake_chat),
        patch.object(auto_fix_service.precheck_service, "run_prechecks", new=fake_precheck),
    ):
        review, data = await _run_review(
            session,
            chapter_id=chapter.id,
            project_id=project.id,
            blueprint=BLUEPRINT,
            l1_markdown="# 总纲\n钟楼悬疑。",
            l2_markdown="# 卷纲\n第一卷 旧钟。",
            continuity_context="无前情。",
            previous_issues=None,
        )
    session.refresh(review)
    return review, data, calls


def test_overturned_pass(session: Session, project: Project, chapter: Chapter) -> None:
    async def chat_impl(call_no: int, messages, kwargs):
        if call_no == 1:
            return review_payload(78, False, [major_issue()], "仅一处对白问题"), {
                "prompt_tokens": 100,
                "completion_tokens": 40,
                "_model": "mock-model",
            }
        return review_payload(88, True, [], "复核通过"), {
            "prompt_tokens": 100,
            "completion_tokens": 40,
            "_model": "mock-model",
        }

    review, data, calls = asyncio.run(run_review_sequence(session, project, chapter, chat_impl))
    assert len(calls) == 2, calls
    assert calls[0]["temperature"] == 0.25 and calls[1]["temperature"] == 0.05, calls
    assert data["passed"] is True and data["score"] == 88, data
    meta = data["consensus_recheck"]
    assert meta["outcome"] == "overturned_pass", meta
    assert meta["first_score"] == 78 and meta["recheck_score"] == 88, meta
    persisted = review_service.review_to_dict(review)
    assert persisted["passed"] is True and persisted["consensus_recheck"]["outcome"] == "overturned_pass"
    traces = session.exec(
        select(ModelTrace).where(ModelTrace.chapter_id == chapter.id).order_by(ModelTrace.created_at)
    ).all()
    assert len(traces) == 2 and all(trace.status == "success" for trace in traces), traces


def test_confirmed_fail(session: Session, project: Project, chapter: Chapter) -> None:
    async def chat_impl(call_no: int, messages, kwargs):
        if call_no == 1:
            return review_payload(76, False, [major_issue()], "首次未通过"), {
                "prompt_tokens": 100,
                "completion_tokens": 40,
                "_model": "mock-model",
            }
        return review_payload(79, False, [major_issue("仍有一处问题")], "复核仍未通过"), {
            "prompt_tokens": 100,
            "completion_tokens": 40,
            "_model": "mock-model",
        }

    review, data, calls = asyncio.run(run_review_sequence(session, project, chapter, chat_impl))
    assert len(calls) == 2, calls
    assert data["passed"] is False and data["score"] == 76, data
    meta = data["consensus_recheck"]
    assert meta["outcome"] == "confirmed_fail", meta
    assert meta["recheck_score"] == 79 and meta["recheck_blocking_count"] == 1, meta
    assert review_service.review_to_dict(review)["score"] == 76


def test_low_second_pass_rejected(session: Session, project: Project, chapter: Chapter) -> None:
    async def chat_impl(call_no: int, messages, kwargs):
        if call_no == 1:
            return review_payload(78, False, [major_issue()], "首次未通过"), {
                "prompt_tokens": 100,
                "completion_tokens": 40,
                "_model": "mock-model",
            }
        return review_payload(79, True, [], "复核自判通过但分数不足"), {
            "prompt_tokens": 100,
            "completion_tokens": 40,
            "_model": "mock-model",
        }

    review, data, calls = asyncio.run(run_review_sequence(session, project, chapter, chat_impl))
    assert len(calls) == 2, calls
    assert data["passed"] is False and data["score"] == 78, data
    meta = data["consensus_recheck"]
    assert meta["outcome"] == "confirmed_fail" and meta["recheck_score"] == 79, meta
    assert "低于 80 分通过线" in meta["note"], meta


def test_recheck_error_keeps_first(session: Session, project: Project, chapter: Chapter) -> None:
    async def chat_impl(call_no: int, messages, kwargs):
        if call_no == 1:
            return review_payload(77, False, [major_issue()], "首次未通过"), {
                "prompt_tokens": 100,
                "completion_tokens": 40,
                "_model": "mock-model",
            }
        raise RuntimeError("复核接口超时")

    review, data, calls = asyncio.run(run_review_sequence(session, project, chapter, chat_impl))
    assert len(calls) == 2, calls
    assert data["passed"] is False and data["score"] == 77, data
    meta = data["consensus_recheck"]
    assert meta["outcome"] == "error" and "保留首次审稿结论" in meta["note"], meta
    traces = session.exec(
        select(ModelTrace).where(ModelTrace.chapter_id == chapter.id).order_by(ModelTrace.created_at)
    ).all()
    assert any(trace.status == "failed" and "consensus_recheck" in (trace.error_message or "") for trace in traces)


def test_two_majors_no_recheck(session: Session, project: Project, chapter: Chapter) -> None:
    async def chat_impl(call_no: int, messages, kwargs):
        return review_payload(
            70, False, [major_issue(), major_issue("第二处重要问题")], "两处重要问题"
        ), {"prompt_tokens": 100, "completion_tokens": 40, "_model": "mock-model"}

    review, data, calls = asyncio.run(run_review_sequence(session, project, chapter, chat_impl))
    assert len(calls) == 1, calls
    assert data["passed"] is False and data.get("consensus_recheck") is None, data


def test_disabled_setting(session: Session, project: Project, chapter: Chapter) -> None:
    config = generation_settings_service.get_stored_config()
    config["review_consensus_recheck"] = False
    generation_settings_service.save_config(session, config)

    async def chat_impl(call_no: int, messages, kwargs):
        return review_payload(78, False, [major_issue()], "首次未通过"), {
            "prompt_tokens": 100,
            "completion_tokens": 40,
            "_model": "mock-model",
        }

    try:
        review, data, calls = asyncio.run(run_review_sequence(session, project, chapter, chat_impl))
        assert len(calls) == 1, calls
        assert data["consensus_recheck"] is None, data
    finally:
        config["review_consensus_recheck"] = True
        generation_settings_service.save_config(session, config)


def test_api_and_frontend(client: TestClient) -> None:
    gs = client.get("/api/generation-settings").json()
    assert gs["config"].get("review_consensus_recheck") is True, gs
    config = gs["config"]
    config["review_consensus_recheck"] = False
    saved = client.put("/api/generation-settings", json={"config": config})
    assert saved.status_code == 200, saved.text
    effective = saved.json().get("effective") or {}
    assert effective.get("review_consensus_recheck") is False, effective
    config["review_consensus_recheck"] = True
    client.put("/api/generation-settings", json={"config": config})
    html = client.get("/").text
    assert 'id="gsReviewConsensusRecheck"' in html
    assert "gsReviewConsensusRecheck" in client.get("/app.js").text


def main() -> None:
    test_trigger_boundaries()
    with TestClient(app) as client:
        with Session(engine) as session:
            project, chapter = seed(session)
            test_overturned_pass(session, project, chapter)
            test_confirmed_fail(session, project, chapter)
            test_low_second_pass_rejected(session, project, chapter)
            test_recheck_error_keeps_first(session, project, chapter)
            test_two_majors_no_recheck(session, project, chapter)
            test_disabled_setting(session, project, chapter)
        test_api_and_frontend(client)
    print("REVIEW_CONSENSUS_FLOW_OK")


if __name__ == "__main__":
    main()