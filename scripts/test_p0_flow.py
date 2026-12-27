"""P0 验收测试：时间线锚点与确定性预检、局部定向修复、通过后自动沉淀前情。"""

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

_DB = Path(tempfile.gettempdir()) / "doubao_writing_p0_flow_smoke.db"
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

from app.agents.fact_agent import FACT_EXTRACT_PROMPT_VERSION  # noqa: E402
from app.agents.recap_agent import RecapAgent  # noqa: E402
from app.agents.review_agent import TARGETED_FIX_PROMPT_VERSION  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Chapter,
    ChapterVersion,
    FactEvent,
    ModelTrace,
    Outline,
    Project,
)
from app.services import (  # noqa: E402
    auto_fix_service,
    chapter_digest_service,
    draft_service,
    fact_service,
    precheck_service,
    timeline_anchor_service,
)

BLUEPRINT = {
    "chapter_no": 2,
    "title": "旧钟再响",
    "summary": "沈砚带着名单去找阿荞对质，确认阿莘十二年前失踪。",
    "target_word_count": [100, 10000],
    "scenes": [
        {
            "scene_no": 1,
            "location": "雾港钟楼",
            "goal": "沈砚核对名单与旧钟时间，阿荞说阿荞记得阿莘十二年前失踪。",
            "must_happen": ["旧钟仍停在十一点四十七分", "阿荞说阿莘十二年前失踪"],
        }
    ],
    "character_arcs": [{"name": "沈砚"}, {"name": "阿荞"}, {"name": "阿莘"}],
}


def seed_chapter(
    session: Session,
    project: Project,
    *,
    chapter_no: int,
    title: str,
    content: str,
    blueprint: dict | None = None,
) -> Chapter:
    chapter = Chapter(
        project_id=project.id,
        chapter_no=chapter_no,
        title=title,
        target_words=1000,
        summary=(blueprint or {}).get("summary", ""),
        blueprint_status="approved" if blueprint else "empty",
        blueprint_json=json.dumps(blueprint or {}, ensure_ascii=False),
    )
    session.add(chapter)
    session.commit()
    session.refresh(chapter)
    draft_service.save_generated_content(
        session,
        chapter,
        content,
        kind="ai_generated",
        label_prefix="AI 正文",
        generator="draft_agent",
        prompt_version="draft_v2",
        model_name="mock-model",
    )
    session.refresh(chapter)
    return chapter


def test_timeline_anchor_context(session: Session, project: Project) -> Chapter:
    l1 = Outline(
        project_id=project.id,
        level="L1",
        version_no=1,
        title="总纲",
        content_md=(
            "1998 年大潮夜，阿莘在雾港钟楼附近失踪，至今已经十二年前的事。\n"
            "旧钟永远停在十一点四十七分，最低潮在十二点四十。"
        ),
        status="approved",
    )
    session.add(l1)
    session.commit()
    chapter1 = seed_chapter(
        session,
        project,
        chapter_no=1,
        title="停摆的旧钟",
        content=(
            "1998 年大潮夜，阿莘在雾港钟楼附近失踪。\n"
            "旧钟停在十一点四十七分，手机潮汐表显示最低潮在十二点四十。\n"
            "钟声在空荡的塔顶响了十三下，沈砚攥紧名单没松手。"
        ),
        blueprint={"chapter_no": 1, "title": "停摆的旧钟", "must_happen": ["旧钟停在十一点四十七分"]},
    )
    chapter2 = seed_chapter(
        session,
        project,
        chapter_no=2,
        title="旧钟再响",
        content="占位正文。",
        blueprint=BLUEPRINT,
    )
    bundle = fact_service.build_continuity_bundle(session, project.id, chapter2, max_chars=6000)
    context = bundle["context"]
    assert "【时间线与数字锚点】" in context, context[:500]
    assert "十一点四十七分" in context or "十二点四十" in context, context[:800]
    assert bundle["stats"]["timeline_anchor_included"] is True, bundle["stats"]
    assert bundle["stats"]["timeline_anchor_chars"] <= 900, bundle["stats"]

    text, stats = timeline_anchor_service.build_timeline_anchor_context(
        session, project, chapter2, BLUEPRINT, max_chars=900
    )
    assert stats["included"] and stats["anchors"] >= 1, stats
    assert "不得自行换算农历/公历/星期" in text
    return chapter2


def test_timeline_prechecks(session: Session, project: Project, chapter2: Chapter) -> None:
    draft = (
        "阿荞说阿莘三年前失踪。\n"
        "手机屏幕亮起：十二点四十，潮水最低。\n"
        "他抬头看钟，又说十二点，潮汐最低。\n"
        "钟声在空荡的塔顶响了十三下，沈砚攥紧名单没松手。\n"
        "他转身冲向楼梯。"
    )
    result = precheck_service.run_prechecks(
        session, project, chapter2, draft, BLUEPRINT
    )
    codes = {item.get("code") for item in result["issues"]}
    assert "timeline_year_conflict" in codes, result["issues"]
    assert "tide_time_conflict" in codes, result["issues"]
    assert "chapter_opening_repeat" in codes, result["issues"]
    year_issue = next(item for item in result["issues"] if item["code"] == "timeline_year_conflict")
    assert year_issue["severity"] == "major", year_issue
    opening_issue = next(item for item in result["issues"] if item["code"] == "chapter_opening_repeat")
    assert opening_issue["severity"] == "major", opening_issue
    assert result["stats"]["timeline"]["year_conflicts"] >= 1, result["stats"]["timeline"]

    clean_draft = "阿荞说阿莘十二年前失踪，随后把名单推到灯下。钟还在十一点四十七分停着。"
    clean = precheck_service.run_prechecks(
        session, project, chapter2, clean_draft, BLUEPRINT
    )
    clean_codes = {item.get("code") for item in clean["issues"]}
    assert "timeline_year_conflict" not in clean_codes, clean["issues"]
    assert "tide_time_conflict" not in clean_codes, clean["issues"]
    assert "chapter_opening_repeat" not in clean_codes, clean["issues"]


def test_targeted_patch_helpers() -> None:
    original = "第一段保持不变，这段文字足够长用于验证唯一匹配。" + "甲" * 160
    bad_sentence = "阿荞说阿莘三年前失踪，语气十分肯定。"
    good_sentence = "阿荞说阿莘十二年前失踪，语气十分肯定。"
    text = original + bad_sentence
    parsed = {
        "patches": [
            {"issue": "年数冲突", "find": bad_sentence, "replace": good_sentence},
            {"issue": "不存在的片段", "find": "这段话并不在原文中出现过", "replace": "替换"},
        ]
    }
    patches = auto_fix_service._extract_targeted_patches(parsed)
    assert len(patches) == 2, patches
    patched, applied, skipped = auto_fix_service._apply_targeted_patches(text, patches)
    assert patched is not None, skipped
    assert good_sentence in patched and bad_sentence not in patched
    assert patched.startswith(original), "未涉及段落必须逐字保留"
    assert len(skipped) == 1, skipped
    assert len(applied) == 1, applied

    duplicate = (original + bad_sentence + bad_sentence)
    patched_dup, applied_dup, skipped_dup = auto_fix_service._apply_targeted_patches(
        duplicate, auto_fix_service._extract_targeted_patches(parsed)[:1]
    )
    assert patched_dup is None and not applied_dup and skipped_dup, (patched_dup, skipped_dup)


def test_auto_fix_targeted_and_digest(session: Session, project: Project) -> None:
    bad_sentence = "阿荞说阿莘三年前失踪，语气十分肯定。"
    good_sentence = "阿荞说阿莘十二年前失踪，语气十分肯定。"
    keep_prefix = "雾港的雨刚停，石阶上还留着一层薄水。" * 8
    keep_suffix = "沈砚把名单折好塞进内袋，转身推开钟楼的木门。" * 6
    draft_text = keep_prefix + bad_sentence + keep_suffix
    chapter = seed_chapter(
        session,
        project,
        chapter_no=3,
        title="对质",
        content=draft_text,
        blueprint={**BLUEPRINT, "chapter_no": 3, "title": "对质"},
    )
    chapter_id = chapter.id

    calls = {"review": 0, "targeted": 0, "recap": 0, "fact": 0, "stream": 0}

    async def fake_chat(messages, **kwargs):
        system = messages[0]["content"]
        if "局部定向修复" in system:
            calls["targeted"] += 1
            payload = {
                "patches": [
                    {"issue": "时间线年数冲突", "find": bad_sentence, "replace": good_sentence}
                ]
            }
            return json.dumps(payload, ensure_ascii=False), {
                "prompt_tokens": 200,
                "completion_tokens": 80,
            }
        if "章节回顾整理器" in system:
            calls["recap"] += 1
            return "回顾：沈砚向阿荞核对名单，确认阿莘十二年前失踪。", {
                "prompt_tokens": 100,
                "completion_tokens": 40,
            }
        if "事实抽取器" in system:
            calls["fact"] += 1
            payload = {
                "events": [
                    {
                        "event_type": "fact",
                        "entity_type": "character",
                        "entity_name": "阿莘",
                        "content": "阿莘十二年前在雾港失踪。",
                        "confidence": 0.9,
                    }
                ]
            }
            return json.dumps(payload, ensure_ascii=False), {
                "prompt_tokens": 120,
                "completion_tokens": 50,
            }
        if "审稿" in system:
            calls["review"] += 1
            if calls["review"] == 1:
                payload = {
                    "score": 72,
                    "passed": False,
                    "summary": "时间线数字冲突",
                    "issues": [
                        {
                            "severity": "major",
                            "category": "continuity",
                            "description": "阿莘失踪年数写成三年前，与蓝图的十二年前冲突",
                            "evidence": bad_sentence,
                            "suggestion": "改成十二年前",
                        }
                    ],
                }
            else:
                payload = {"score": 92, "passed": True, "summary": "通过", "issues": []}
            return json.dumps(payload, ensure_ascii=False), {
                "prompt_tokens": 200,
                "completion_tokens": 80,
            }
        raise AssertionError(f"unexpected chat call: {system[:50]}")

    async def fake_stream(messages, **kwargs):
        calls["stream"] += 1
        raise AssertionError("局部定向修复成功时不应回退整章 stream 修复")
        yield ""

    events: list[tuple[str, dict]] = []

    async def run_loop() -> None:
        async for event, data in auto_fix_service.run_auto_fix_loop(
            chapter_id=chapter_id,
            project_id=project.id,
            blueprint={**BLUEPRINT, "chapter_no": 3, "title": "对质"},
            blueprint_version_id=None,
            l1_markdown="1998 年大潮夜，阿莘在雾港失踪。",
            l2_markdown="第二卷：旧钟与名单。",
            max_fix_rounds=1,
            fix_scope="blocker_major",
        ):
            events.append((event, data))

    with patch.object(auto_fix_service.llm_gateway, "chat", fake_chat), patch.object(
        auto_fix_service.llm_gateway, "chat_stream", fake_stream
    ):
        asyncio.run(run_loop())

    names = [name for name, _ in events]
    assert "error" not in names, dict(events).get("error")
    assert "fix_targeted_applied" in names, names
    assert "fix_fallback" not in names, names
    assert "digest_start" in names and "digest_done" in names, names
    fix_saved = next(data for name, data in events if name == "fix_saved")
    assert fix_saved["fix_mode"] == "targeted", fix_saved
    assert fix_saved["patches_applied"] == 1, fix_saved
    done = next(data for name, data in events if name == "done")
    assert done["reason"] == "passed", done
    assert done["auto_digest"]["ok"] is True, done["auto_digest"]
    assert done["auto_digest"]["recap"]["status"] == "saved", done["auto_digest"]
    assert done["auto_digest"]["facts"]["status"] == "created", done["auto_digest"]
    assert done["auto_digest"]["facts"]["created_count"] == 1, done["auto_digest"]
    assert calls["targeted"] == 1 and calls["stream"] == 0, calls
    assert calls["review"] == 2, calls
    assert calls["recap"] == 1 and calls["fact"] == 1, calls

    session.expire_all()
    chapter = session.get(Chapter, chapter_id)
    current_version = session.get(ChapterVersion, chapter.current_version_id)
    assert good_sentence in current_version.content_md
    assert bad_sentence not in current_version.content_md
    assert current_version.content_md.startswith(keep_prefix)
    assert current_version.content_md.endswith(keep_suffix)
    assert chapter.recap == "回顾：沈砚向阿荞核对名单，确认阿莘十二年前失踪。"
    facts = session.exec(select(FactEvent).where(FactEvent.chapter_id == chapter_id)).all()
    assert len(facts) == 1 and facts[0].status == "proposed", facts
    assert "阿莘十二年前" in (facts[0].content or "")
    traces = session.exec(select(ModelTrace).where(ModelTrace.chapter_id == chapter_id)).all()
    prompt_versions = {trace.prompt_version for trace in traces}
    assert TARGETED_FIX_PROMPT_VERSION in prompt_versions, prompt_versions
    assert RecapAgent.prompt_version in prompt_versions, prompt_versions
    assert FACT_EXTRACT_PROMPT_VERSION in prompt_versions, prompt_versions


def test_targeted_fallback_full_rewrite(session: Session, project: Project) -> None:
    draft_text = "钟楼的门开着。" * 30
    chapter = seed_chapter(
        session,
        project,
        chapter_no=4,
        title="钟楼",
        content=draft_text,
        blueprint={**BLUEPRINT, "chapter_no": 4, "title": "钟楼"},
    )
    chapter_id = chapter.id
    calls = {"review": 0, "targeted": 0, "stream": 0}

    async def fake_chat(messages, **kwargs):
        system = messages[0]["content"]
        if "局部定向修复" in system:
            calls["targeted"] += 1
            return json.dumps({"patches": [{"find": "不存在的片段内容", "replace": "无效"}]}), {
                "prompt_tokens": 50,
                "completion_tokens": 20,
            }
        if "审稿" in system:
            calls["review"] += 1
            payload = {
                "score": 70,
                "passed": False,
                "summary": "结尾没钩子",
                "issues": [
                    {
                        "severity": "major",
                        "category": "blueprint",
                        "description": "章末钩子未落实",
                        "evidence": "结尾平淡",
                        "suggestion": "补钩子",
                    }
                ],
            }
            return json.dumps(payload, ensure_ascii=False), {
                "prompt_tokens": 100,
                "completion_tokens": 50,
            }
        raise AssertionError(f"unexpected chat call: {system[:50]}")

    async def fake_stream(messages, **kwargs):
        calls["stream"] += 1
        fixed = "钟楼的门开着，但门后多了一串湿脚印。" * 20
        for i in range(0, len(fixed), 120):
            yield fixed[i : i + 120]

    events: list[tuple[str, dict]] = []

    async def run_loop() -> None:
        async for event, data in auto_fix_service.run_auto_fix_loop(
            chapter_id=chapter_id,
            project_id=project.id,
            blueprint={**BLUEPRINT, "chapter_no": 4, "title": "钟楼"},
            blueprint_version_id=None,
            l1_markdown="L1",
            l2_markdown="L2",
            max_fix_rounds=1,
            fix_scope="blocker_major",
        ):
            events.append((event, data))

    with patch.object(auto_fix_service.llm_gateway, "chat", fake_chat), patch.object(
        auto_fix_service.llm_gateway, "chat_stream", fake_stream
    ):
        asyncio.run(run_loop())
    names = [name for name, _ in events]
    assert "fix_fallback" in names, names
    assert "fix_saved" in names, names
    fix_saved = next(data for name, data in events if name == "fix_saved")
    assert fix_saved["fix_mode"] == "full_rewrite", fix_saved
    assert calls["targeted"] == 1 and calls["stream"] == 1, calls


def test_digest_skips_existing(session: Session, project: Project) -> None:
    chapter = seed_chapter(
        session,
        project,
        chapter_no=5,
        title="已有回顾",
        content="沈砚合上名单，走向码头。" * 20,
        blueprint={**BLUEPRINT, "chapter_no": 5, "title": "已有回顾"},
    )
    chapter.recap = "作者手写回顾，不能被覆盖。"
    session.add(chapter)
    session.commit()
    session.refresh(chapter)
    result = asyncio.run(chapter_digest_service.digest_passed_chapter(session, chapter))
    assert result["recap"]["status"] == "skipped", result
    session.expire_all()
    chapter = session.get(Chapter, chapter.id)
    assert chapter.recap == "作者手写回顾，不能被覆盖。"


def main() -> None:
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        with Session(engine) as session:
            project = Project(title="P0 测试项目", genre="悬疑")
            session.add(project)
            session.commit()
            session.refresh(project)
            chapter2 = test_timeline_anchor_context(session, project)
            test_timeline_prechecks(session, project, chapter2)
            test_targeted_patch_helpers()
            test_auto_fix_targeted_and_digest(session, project)
            test_targeted_fallback_full_rewrite(session, project)
            test_digest_skips_existing(session, project)
    print("P0_FLOW_OK")


if __name__ == "__main__":
    main()