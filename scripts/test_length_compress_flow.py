"""自动修复超长后的篇幅压缩兜底测试（临时库，不访问真实模型）。"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_length_compress_smoke.db"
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

from app.agents.review_agent import COMPRESS_PROMPT_VERSION, FIX_PROMPT_VERSION  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, ChapterReview, ChapterVersion, ModelTrace, Project  # noqa: E402
from app.services import auto_fix_service, draft_service  # noqa: E402

BLUEPRINT = {
    "chapter_no": 1,
    "title": "停摆的旧钟",
    "summary": "测试自动压缩",
    "target_word_count": [900, 1200],
    "scenes": [{"scene_no": 1, "location": "钟楼", "goal": "发现名单"}],
}


def make_chapter(session: Session, title: str) -> tuple[Project, Chapter, str]:
    project = Project(title=title, genre="悬疑")
    session.add(project)
    session.commit()
    session.refresh(project)
    chapter = Chapter(
        project_id=project.id,
        chapter_no=1,
        title="停摆的旧钟",
        target_words=1000,
        blueprint_status="approved",
    )
    session.add(chapter)
    session.commit()
    session.refresh(chapter)
    draft = "灯" * 1300
    draft_service.save_generated_content(
        session,
        chapter,
        draft,
        kind="ai_generated",
        label_prefix="AI 正文",
        generator="draft_agent",
        prompt_version="draft_v2",
        model_name="mock-model",
    )
    session.refresh(chapter)
    return project, chapter, draft


def make_fake_chat(mode: str):
    review_calls = {"count": 0}
    compress_calls = {"count": 0}

    async def fake_chat(messages, **kwargs):
        system = messages[0]["content"]
        user = messages[-1]["content"]
        if "局部定向修复" in system:
            return json.dumps({"patches": []}, ensure_ascii=False), {
                "prompt_tokens": 100,
                "completion_tokens": 20,
            }
        if "章节回顾整理器" in system:
            return "回顾：修复后的章节关键推进。", {
                "prompt_tokens": 100,
                "completion_tokens": 40,
            }
        if "事实抽取器" in system:
            return json.dumps({"events": []}, ensure_ascii=False), {
                "prompt_tokens": 100,
                "completion_tokens": 20,
            }
        if "篇幅压缩" in system or "只压缩下面正文" in user:
            compress_calls["count"] += 1
            if mode == "fail_compress":
                raise RuntimeError("模拟压缩调用失败")
            if mode == "no_gain":
                return "更长的文本" * 500, {"prompt_tokens": 100, "completion_tokens": 500}
            if mode == "chunk_fallback":
                budget_match = re.search(r"不超过 (\d+) 字", user)
                if "只压缩下面正文片段" in user and budget_match:
                    return "字" * int(budget_match.group(1)), {
                        "prompt_tokens": 100,
                        "completion_tokens": 300,
                    }
                return "修" * 1500, {"prompt_tokens": 100, "completion_tokens": 300}
            if mode == "two_pass":
                text = "压" * 1250 if compress_calls["count"] == 1 else "压" * 1100
                return text, {"prompt_tokens": 100, "completion_tokens": 300}
            return "压" * 1100, {"prompt_tokens": 100, "completion_tokens": 300}
        review_calls["count"] += 1
        if review_calls["count"] == 1:
            data = {
                "score": 72,
                "passed": False,
                "summary": "对白单薄",
                "issues": [
                    {
                        "severity": "major",
                        "category": "prose",
                        "description": "对白缺少动作与场景描写，推进单薄",
                        "evidence": "连续对白",
                        "suggestion": "补充动作与场景描写",
                    }
                ],
            }
        else:
            data = {"score": 92, "passed": True, "summary": "通过", "issues": []}
        return json.dumps(data, ensure_ascii=False), {"prompt_tokens": 100, "completion_tokens": 80}

    return fake_chat, review_calls, compress_calls


async def fake_stream(messages, **kwargs):
    long_fix = "修" * 1500
    for i in range(0, len(long_fix), 500):
        yield long_fix[i : i + 500]


async def run_case(mode: str) -> None:
    with Session(engine) as session:
        project, chapter, draft = make_chapter(session, f"压缩测试-{mode}")
        chapter_id = chapter.id
        project_id = project.id

    fake_chat, review_calls, compress_calls = make_fake_chat(mode)
    events: list[tuple[str, dict]] = []
    with patch.object(auto_fix_service.llm_gateway, "chat", fake_chat), patch.object(
        auto_fix_service.llm_gateway, "chat_stream", fake_stream
    ):
        async for event, data in auto_fix_service.run_auto_fix_loop(
            chapter_id=chapter_id,
            project_id=project_id,
            blueprint=BLUEPRINT,
            blueprint_version_id=None,
            l1_markdown="L1",
            l2_markdown="L2",
            max_fix_rounds=1,
            fix_scope="blocker_major",
        ):
            events.append((event, data))

    names = [name for name, _ in events]
    assert "length_compress_start" in names, names
    assert "length_compress_done" in names, names
    assert "fix_saved" in names, names
    compress_done = next(data for name, data in events if name == "length_compress_done")
    if mode == "two_pass":
        expected_compress_calls = 2
    elif mode == "no_gain":
        expected_compress_calls = 4  # 3 次整章压缩 + 1 次分块压缩兜底
    elif mode == "chunk_fallback":
        expected_compress_calls = 4  # 3 次整章无进展 + 1 次分块压缩成功
    else:
        expected_compress_calls = 1
    assert compress_calls["count"] == expected_compress_calls, compress_calls
    # P1：no_gain / fail_compress 正文仍远超蓝图上限，第二次复核由本地预检短路，不再调用模型。
    expected_model_reviews = 1 if mode in {"no_gain", "fail_compress"} else 2
    assert review_calls["count"] == expected_model_reviews, review_calls

    with Session(engine) as session:
        chapter = session.get(Chapter, chapter_id)
        versions = session.exec(
            select(ChapterVersion)
            .where(ChapterVersion.chapter_id == chapter_id)
            .order_by(ChapterVersion.version_no)
        ).all()
        traces = session.exec(
            select(ModelTrace).where(ModelTrace.chapter_id == chapter_id)
        ).all()
        reviews = session.exec(
            select(ChapterReview).where(ChapterReview.chapter_id == chapter_id)
        ).all()

    assert len(versions) == 2, [v.version_no for v in versions]
    fix_version = versions[-1]
    assert fix_version.kind == "ai_fixed"
    if mode == "chunk_fallback":
        assert compress_done["accepted"] is True
        assert compress_done["within_limit"] is True
        assert compress_done["before_words"] == 1500
        assert compress_done["after_words"] == 1040
        assert compress_done["attempts"] == 4
        assert fix_version.content_md == "字" * 1040
        assert chapter.word_count == 1040
    elif mode in {"ok", "two_pass"}:
        assert compress_done["accepted"] is True
        assert compress_done["within_limit"] is True
        assert compress_done["before_words"] == 1500
        assert compress_done["after_words"] == 1100
        assert compress_done["attempts"] == expected_compress_calls
        assert fix_version.content_md == "压" * 1100
        assert chapter.word_count == 1100
    else:
        assert compress_done["accepted"] is False
        assert fix_version.content_md == "修" * 1500
        assert chapter.word_count == 1500

    trace_versions = {t.prompt_version for t in traces if t.agent_name == "fix_agent"}
    assert FIX_PROMPT_VERSION in trace_versions, trace_versions
    assert COMPRESS_PROMPT_VERSION in trace_versions, trace_versions
    compress_trace = next(
        t for t in traces if t.prompt_version == COMPRESS_PROMPT_VERSION
    )
    if mode == "fail_compress":
        assert compress_trace.status == "failed"
        assert "模拟压缩调用失败" in (compress_trace.error_message or "")
    else:
        assert compress_trace.status == "success"
    if mode == "no_gain":
        compress_traces = [
            t for t in traces if t.prompt_version == COMPRESS_PROMPT_VERSION
        ]
        assert len(compress_traces) == 4, len(compress_traces)
        assert "上一轮压缩稿仍有约" in compress_traces[1].request_json
        assert "只压缩下面正文片段" in compress_traces[-1].request_json
    if mode == "chunk_fallback":
        chunk_traces = [
            t
            for t in traces
            if t.prompt_version == COMPRESS_PROMPT_VERSION
            and "只压缩下面正文片段" in t.request_json
        ]
        assert len(chunk_traces) == 1, len(chunk_traces)
        assert "不超过 1040 字" in chunk_traces[0].request_json
    assert len(reviews) == 2
    if mode in {"no_gain", "fail_compress"}:
        assert any(r.model_name == "local_precheck" for r in reviews), [r.model_name for r in reviews]


def main() -> None:
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        asyncio.run(run_case("ok"))
        asyncio.run(run_case("two_pass"))
        asyncio.run(run_case("chunk_fallback"))
        asyncio.run(run_case("no_gain"))
        asyncio.run(run_case("fail_compress"))
    print("LENGTH_COMPRESS_FLOW_OK")


if __name__ == "__main__":
    main()
