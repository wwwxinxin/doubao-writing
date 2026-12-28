"""时间锚点冲突防护与统一字数口径验收测试。"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_time_anchor_guard_smoke.db"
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

from app.agents.base import build_date_anchor_guard  # noqa: E402
from app.agents.blueprint_agent import DEFAULT_SYSTEM_PROMPT as BLUEPRINT_PROMPT  # noqa: E402
from app.agents.draft_agent import DraftAgent  # noqa: E402
from app.agents.review_agent import ReviewAgent  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, Project  # noqa: E402
from app.routers.chapters import count_words as chapter_count_words  # noqa: E402
from app.services import draft_service, writing_stats_service  # noqa: E402

BLUEPRINT = {
    "chapter_no": 1,
    "title": "旧钟",
    "pov": "第三人称",
    "target_word_count": [900, 1200],
    "scenes": [
        {
            "scene_no": 1,
            "location": "钟楼",
            "goal": "发现名单",
            "must_happen": ["名单最后一页出现沈砚的名字和明天的日期"],
        }
    ],
    "chapter_end_hook": "名单上出现沈砚的名字和明天的日期",
}


def test_guard_detection() -> None:
    guard = build_date_anchor_guard(BLUEPRINT, "【时间线与数字锚点】旧案发生在1998年。")
    assert "日期锚点约束（最高优先级）" in guard, guard
    assert "不得自行编造公历日期" in guard
    assert "不得仅因正文使用相对时间" in guard

    # 连续性上下文已有完整月-日锚点：不再触发降级约束
    assert build_date_anchor_guard(BLUEPRINT, "前文写着：1998年5月3日登船。") == ""
    assert build_date_anchor_guard(BLUEPRINT, "日历上写着 1998-05-03。") == ""

    # 蓝图本身给出具体月-日：允许模型使用该日期
    dated_blueprint = {
        "must_happen": ["5月3日傍晚在码头交出名单"],
        "chapter_end_hook": "名单日期是5月3日",
    }
    assert build_date_anchor_guard(dated_blueprint, "") == ""

    # 不含日期要求的蓝图不触发
    plain_blueprint = {"must_happen": ["沈砚在钟楼发现名单"], "chapter_end_hook": "钟声响起"}
    assert build_date_anchor_guard(plain_blueprint, "") == ""

    # 仅有年份不足以换算“明天”的月日，仍需防护
    assert "日期锚点约束" in build_date_anchor_guard(BLUEPRINT, "【时间线与数字锚点】1998年旧案。")

    # 蓝图直接要求星期也触发
    weekday_blueprint = {"must_happen": ["名单背面写着星期五"]}
    assert "日期锚点约束" in build_date_anchor_guard(weekday_blueprint, "")


def test_prompt_injection() -> None:
    project = Project(title="守护测试", genre="悬疑")
    chapter = Chapter(project_id="p1", chapter_no=1, title="旧钟", target_words=1000)
    draft = "钟楼里很安静。" * 40
    review = {"score": 78, "passed": False, "issues": [], "summary": "待修复"}

    draft_messages = DraftAgent.build_messages(
        project, chapter, BLUEPRINT, "L1", "L2", "【时间线与数字锚点】1998年旧案。"
    )
    assert "日期锚点约束" in draft_messages[-1]["content"]
    assert "不得编造日历日期" in draft_messages[0]["content"]

    review_messages = ReviewAgent.build_review_messages(
        project, chapter, draft, BLUEPRINT, "L1", "L2", "【时间线与数字锚点】1998年旧案。"
    )
    assert "日期锚点约束" in review_messages[-1]["content"]
    assert "不得仅因未换算成具体日历日期" in review_messages[0]["content"]

    fix_messages = ReviewAgent.build_fix_messages(
        project, chapter, draft, BLUEPRINT, review, "【时间线与数字锚点】1998年旧案。"
    )
    assert "日期锚点约束" in fix_messages[-1]["content"]
    assert "不得凭空补造具体日期" in fix_messages[0]["content"]

    targeted_messages = ReviewAgent.build_targeted_fix_messages(
        project, chapter, draft, BLUEPRINT, review, "【时间线与数字锚点】1998年旧案。"
    )
    assert "日期锚点约束" in targeted_messages[-1]["content"]

    # 已有明确月-日锚点时，不注入该降级约束
    anchored_messages = DraftAgent.build_messages(
        project, chapter, BLUEPRINT, "L1", "L2", "【时间线与数字锚点】1998年5月3日登船。"
    )
    assert "日期锚点约束" not in anchored_messages[-1]["content"]

    # 蓝图阶段就禁止要求无锚点的具体日期/星期
    assert "不得在 must_happen" in BLUEPRINT_PROMPT
    assert "日期锚点" in BLUEPRINT_PROMPT


def test_unified_word_count(client: TestClient) -> None:
    text = "你好，世界！Hello world 123\n钟楼里的旧钟。"
    expected = draft_service.count_words(text)
    assert expected > 0
    assert chapter_count_words(text) == expected
    assert writing_stats_service.count_version_words(text) == expected

    # 手动保存正文后，章节字数与统一口径一致
    with Session(engine) as session:
        project = Project(title="字数测试", genre="悬疑")
        session.add(project)
        session.commit()
        session.refresh(project)
        chapter = Chapter(
            project_id=project.id,
            chapter_no=1,
            title="字数测试",
            target_words=1000,
            blueprint_status="approved",
        )
        session.add(chapter)
        session.commit()
        session.refresh(chapter)
        chapter_id = chapter.id
        project_id = project.id

    response = client.put(f"/api/chapters/{chapter_id}/content", json={"content_md": text})
    assert response.status_code == 200, response.text
    version_data = response.json()
    with Session(engine) as session:
        saved = session.get(Chapter, chapter_id)
        assert saved is not None and saved.word_count == expected, saved
        assert saved.project_id == project_id
        restored = session.get(Chapter, chapter_id)
        assert restored.current_version_id == version_data["id"]


def main() -> None:
    test_guard_detection()
    with TestClient(app) as client:
        test_prompt_injection()
        test_unified_word_count(client)
    print("TIME_ANCHOR_GUARD_OK")


if __name__ == "__main__":
    main()