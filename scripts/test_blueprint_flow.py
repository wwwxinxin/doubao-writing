"""蓝图闭环冒烟测试：使用临时 SQLite 和模拟模型响应。

运行：uv run python scripts/test_blueprint_flow.py
"""

from __future__ import annotations

import json
import os
import tempfile
import sys
import time
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_blueprint_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def l1_payload() -> dict:
    return {
        "title": "蓝图测试小说",
        "logline": "一个普通职员在规则怪谈城市中寻找失踪妹妹。",
        "theme": "普通人在秩序崩坏时仍选择守护他人。",
        "worldview": {"setting": "现代都市背后存在规则空间"},
        "characters": [{"name": "林默", "goal": "找到妹妹", "flaw": "过度谨慎"}],
        "volumes": [{"title": "第一卷：规则初现", "goal": "活过第一个副本"}],
    }


def l2_payload() -> dict:
    return {
        "volume_title": "第一卷：规则初现",
        "core_conflict": "林默必须在陌生规则中活下来并找到妹妹线索。",
        "chapters": [
            {
                "chapter_no": 1,
                "title": "深夜通知",
                "goal": "建立异常事件和主角动机",
                "conflict": "主角收到不能违背的通知",
                "summary": "林默收到失踪妹妹发来的规则短信。",
                "hook": "短信要求他在零点前进入废弃地铁站。",
            }
        ],
    }


def fact_payload() -> dict:
    return {
        "events": [
            {
                "event_type": "state_change",
                "entity_type": "goal",
                "entity_name": "林默",
                "content": "林默决定进入废弃地铁站寻找妹妹线索。",
                "confidence": 0.95,
            },
            {
                "event_type": "foreshadow",
                "operation": "plant",
                "entity_type": "item",
                "entity_name": "旧手机",
                "foreshadow_key": "missing_sister_phone",
                "foreshadow_title": "妹妹的异常短信",
                "content": "旧手机中保存着妹妹发来的地铁站规则短信。",
                "confidence": 0.9,
            },
        ]
    }


def review_payload() -> dict:
    return {
        "score": 72,
        "passed": False,
        "summary": "主线事件完整，但主角动机呈现不足，结尾钩子可以更强。",
        "issues": [
            {
                "severity": "major",
                "category": "character",
                "description": "林默决定进入地铁站前的心理转折不足。",
                "evidence": "原文只有直接行动，缺少对妹妹线索的反应。",
                "suggestion": "增加他看到旧手机短信后的犹豫和决定依据。",
            },
            {
                "severity": "minor",
                "category": "pacing",
                "description": "环境描写可以更集中。",
                "evidence": "站台灯光描写重复。",
                "suggestion": "合并重复意象，保留结尾异常灯光。",
            },
        ],
    }


def blueprint_payload() -> dict:
    return {
        "chapter_no": 1,
        "title": "深夜通知",
        "summary": "林默收到异常短信，在怀疑与救妹之间做出选择。",
        "pov": "第三人称限知",
        "target_word_count": [2500, 3200],
        "scenes": [
            {
                "scene_no": 1,
                "location": "林默出租屋",
                "goal": "建立日常与妹妹失踪背景",
                "conflict": "警方仍无进展，林默不愿放弃",
                "must_happen": ["展示妹妹留下的旧手机", "出现第一条异常规则"],
                "forbidden": ["不能提前解释规则空间全貌"],
            }
        ],
        "character_arcs": [
            {
                "name": "林默",
                "emotion_start": "疲惫压抑",
                "emotion_end": "恐惧但坚定",
                "decision": "决定前往废弃地铁站",
            }
        ],
        "foreshadow_ops": [
            {"operation": "plant", "content": "妹妹短信中的地铁站编号"},
        ],
        "expected_state_changes": [
            {"type": "goal", "content": "林默从等待警方转为主动进入规则空间"},
        ],
        "chapter_end_hook": "地铁站入口在零点后出现本不该存在的灯光。",
        "forbidden": ["不能让主角无代价获得超能力"],
    }


async def fake_chat(messages, **kwargs):
    system = messages[0]["content"]
    if "事实抽取" in system:
        data = fact_payload()
    elif "审稿" in system:
        data = review_payload()
    elif "施工蓝图" in system:
        data = blueprint_payload()
    elif "L2" in system or "卷纲" in system:
        data = l2_payload()
    else:
        data = l1_payload()
    return json.dumps(data, ensure_ascii=False), {"prompt_tokens": 100, "completion_tokens": 200}


async def fake_chat_stream(messages, **kwargs):
    text = "林默走进废弃地铁站，站台的灯一盏盏亮起。\n\n他握紧妹妹留下的旧手机，知道自己已经没有退路。"
    for chunk in [text[i : i + 12] for i in range(0, len(text), 12)]:
        yield chunk


def approve_latest(client: TestClient, project_id: str, level: str) -> dict:
    outlines = client.get(
        f"/api/outlines/project/{project_id}", params={"level": level}
    ).json()
    assert outlines, f"缺少 {level} 大纲"
    response = client.post(f"/api/outlines/{outlines[0]['id']}/approve")
    assert response.status_code == 200, response.text
    return response.json()


def run_batch_recap_job(client, project_id: str, params: dict | None = None):
    response = client.post(
        f"/api/chapters/project/{project_id}/recaps/batch",
        params=params or {},
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]

    events_response = client.get(f"/api/jobs/{job_id}/events")
    assert events_response.status_code == 200, events_response.text

    job_response = client.get(f"/api/jobs/{job_id}")
    assert job_response.status_code == 200, job_response.text
    return job_response.json(), events_response.text


def parse_sse_done(text: str) -> dict:
    done_blocks = [
        block for block in text.split("\n\n") if "event: done" in block
    ]
    assert done_blocks, text
    data_line = next(
        line[len("data:") :].strip()
        for line in done_blocks[-1].splitlines()
        if line.startswith("data:")
    )
    return json.loads(data_line)


def main() -> None:
    with TestClient(app) as client:
        project = client.post(
            "/api/projects",
            json={"title": "蓝图闭环测试", "genre": "都市悬疑"},
        )
        assert project.status_code == 201, project.text
        project_id = project.json()["id"]

        chapter = client.post(
            f"/api/chapters/project/{project_id}",
            json={"chapter_no": 1, "title": "深夜通知"},
        )
        assert chapter.status_code == 201, chapter.text
        chapter_id = chapter.json()["id"]

        blocked = client.post(f"/api/chapters/{chapter_id}/blueprint/generate")
        assert blocked.status_code == 409, blocked.text

        with patch("app.llm.gateway.llm_gateway.chat", fake_chat):
            l1 = client.post(
                f"/api/outlines/project/{project_id}/generate-l1",
                json={"instruction": None},
            )
            assert l1.status_code == 201, l1.text
            approve_latest(client, project_id, "L1")

            l2 = client.post(
                f"/api/outlines/project/{project_id}/generate-l2",
                json={"instruction": None},
            )
            assert l2.status_code == 201, l2.text
            approve_latest(client, project_id, "L2")

            generated = client.post(f"/api/chapters/{chapter_id}/blueprint/generate")
            assert generated.status_code == 202, generated.text
            job = generated.json()

            final_job = None
            for _ in range(50):
                job_response = client.get(f"/api/jobs/{job['id']}")
                assert job_response.status_code == 200, (
                    job_response.status_code,
                    job_response.text,
                    job,
                )
                final_job = job_response.json()
                if final_job["status"] in {"succeeded", "failed"}:
                    break
                time.sleep(0.1)

            assert final_job is not None
            assert final_job["status"] == "succeeded", final_job

        blueprint_response = client.get(f"/api/chapters/{chapter_id}/blueprint")
        assert blueprint_response.status_code == 200, blueprint_response.text
        blueprint = blueprint_response.json()
        assert blueprint["blueprint_status"] == "draft"
        assert blueprint["blueprint"]["scenes"][0]["location"] == "林默出租屋"
        assert blueprint["version_no"] == 1

        invalid = client.put(
            f"/api/chapters/{chapter_id}/blueprint",
            json={"blueprint": {}},
        )
        assert invalid.status_code == 400, invalid.text

        edited = blueprint_payload()
        edited["summary"] = "人工修改后的蓝图摘要。"
        saved = client.put(
            f"/api/chapters/{chapter_id}/blueprint",
            json={"blueprint": edited},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["version_no"] == 2

        approved = client.post(f"/api/chapters/{chapter_id}/blueprint/approve")
        assert approved.status_code == 200, approved.text
        assert approved.json()["blueprint_status"] == "approved"

        locked_edit = client.put(
            f"/api/chapters/{chapter_id}/blueprint",
            json={"blueprint": edited},
        )
        assert locked_edit.status_code == 409, locked_edit.text

        versions = client.get(f"/api/chapters/{chapter_id}/versions")
        assert versions.status_code == 200
        blueprint_versions = [v for v in versions.json() if v["kind"] == "blueprint"]
        assert len(blueprint_versions) == 2, blueprint_versions

        content_before_draft = client.get(f"/api/chapters/{chapter_id}/content")
        assert content_before_draft.status_code == 200, content_before_draft.text
        assert content_before_draft.json()["content_md"] == ""
        assert content_before_draft.json()["version_id"] is None
        assert content_before_draft.json()["version_no"] is None

        # 异常旧数据可能把 current 指针留在蓝图版本上，导出仍只能取正文版本。
        from app.database import Session as PointerSession, engine as pointer_engine
        from app.models import Chapter as PointerChapter

        with PointerSession(pointer_engine) as db:
            chapter_row = db.get(PointerChapter, chapter_id)
            chapter_row.current_version_id = blueprint_versions[-1]["id"]
            db.add(chapter_row)
            db.commit()

        export_with_blueprint_pointer = client.get(f"/api/chapters/{chapter_id}/export")
        assert export_with_blueprint_pointer.status_code == 200
        assert "建立日常与妹妹失踪背景" not in export_with_blueprint_pointer.text

        chapter_detail = client.get(f"/api/chapters/{chapter_id}")
        assert chapter_detail.status_code == 200
        assert chapter_detail.json()["status"] == "ready_for_draft"

        lock_response = client.put(
            f"/api/chapters/{chapter_id}/lock",
            json={"locked": True},
        )
        assert lock_response.status_code == 200, lock_response.text
        assert lock_response.json()["locked"] is True

        locked_content = client.put(
            f"/api/chapters/{chapter_id}/content",
            json={"content_md": "锁定后不应写入", "label": None},
        )
        assert locked_content.status_code == 409, locked_content.text
        assert client.post(f"/api/chapters/{chapter_id}/draft/stream").status_code == 409
        assert client.post(f"/api/chapters/{chapter_id}/fix/stream").status_code == 409
        assert client.post(f"/api/chapters/{chapter_id}/auto-fix/stream").status_code == 409

        unlock_response = client.put(
            f"/api/chapters/{chapter_id}/lock",
            json={"locked": False},
        )
        assert unlock_response.status_code == 200, unlock_response.text
        assert unlock_response.json()["locked"] is False

        manual_content = client.put(
            f"/api/chapters/{chapter_id}/content",
            json={"content_md": "林默走进地铁站，站台灯光忽明忽暗。", "label": None},
        )
        assert manual_content.status_code == 200, manual_content.text

        chapter_after_save = client.get(f"/api/chapters/{chapter_id}")
        assert chapter_after_save.status_code == 200
        assert chapter_after_save.json()["status"] == "draft_ready"

        chapter_export = client.get(f"/api/chapters/{chapter_id}/export")
        assert chapter_export.status_code == 200, chapter_export.text
        assert chapter_export.headers["content-type"].startswith("text/markdown")
        assert "attachment" in chapter_export.headers["content-disposition"]
        assert "林默走进地铁站" in chapter_export.text
        assert chapter_export.text.startswith("# 第")

        with patch("app.llm.gateway.llm_gateway.chat_stream", fake_chat_stream):
            stream_response = client.post(f"/api/chapters/{chapter_id}/draft/stream")
            assert stream_response.status_code == 200, stream_response.text
            assert "event: done" in stream_response.text
            assert "林默走进废弃地铁站" in stream_response.text

        active_generation = client.get(f"/api/chapters/{chapter_id}/generation")
        assert active_generation.status_code == 200
        assert active_generation.json()["active"] is False

        replayed_stream = client.get(
            f"/api/chapters/{chapter_id}/generation/stream"
        )
        assert replayed_stream.status_code == 200, replayed_stream.text
        assert "event: snapshot" in replayed_stream.text
        assert "event: done" in replayed_stream.text
        assert "林默走进废弃地铁站" in replayed_stream.text

        draft_content = client.get(f"/api/chapters/{chapter_id}/content")
        assert draft_content.status_code == 200
        assert "旧手机" in draft_content.json()["content_md"]

        draft_versions = client.get(f"/api/chapters/{chapter_id}/versions").json()
        assert any(v["kind"] == "ai_generated" for v in draft_versions)

        draft_jobs = client.get(
            "/api/jobs",
            params={"chapter_id": chapter_id, "limit": 100},
        ).json()
        draft_generation_job = next(
            job for job in draft_jobs if job["job_type"] == "draft_generate"
        )
        assert draft_generation_job["status"] == "succeeded", draft_generation_job
        assert draft_generation_job["max_attempts"] == 1
        assert draft_generation_job["result_json"]
        assert "version_id" in draft_generation_job["result_json"]

        draft_job_events = client.get(
            f"/api/jobs/{draft_generation_job['id']}/events"
        )
        assert draft_job_events.status_code == 200, draft_job_events.text
        assert "event: start" in draft_job_events.text
        assert "event: done" in draft_job_events.text
        assert "event: delta" not in draft_job_events.text

        draft_event_records = client.get(
            f"/api/jobs/{draft_generation_job['id']}/event-records"
        )
        assert draft_event_records.status_code == 200, draft_event_records.text
        event_records = draft_event_records.json()
        assert [event["sequence"] for event in event_records] == list(
            range(1, len(event_records) + 1)
        )
        assert {event["event_type"] for event in event_records} >= {"start", "done"}
        assert all(event["event_type"] != "delta" for event in event_records)
        assert all(isinstance(event["data"], dict) for event in event_records)

        missing_continuation_response = client.post(
            f"/api/chapters/{chapter_id}/draft/stream",
            params={"checkpoint_job_id": "missing-job"},
        )
        assert missing_continuation_response.status_code == 404

        from app.database import Session as ContinueDbSession, engine as continue_engine
        from app.models import Job as ContinueJob
        from app.services import (
            draft_service as continue_draft_service,
            job_service as continue_job_service,
        )

        repeated_sentence = "林默走进废弃地铁站，站台的灯一盏盏亮起。"
        continuation_prefix = (
            "中断前缀：林默停在站台入口，听见隧道里传来脚步声。" + repeated_sentence
        )

        merged_preview, appended_preview = (
            continue_draft_service.build_continuation_content(
                continuation_prefix,
                repeated_sentence + "\n\n他握紧旧手机。",
            )
        )
        assert merged_preview.count(repeated_sentence) == 1
        assert appended_preview.startswith("他握紧旧手机。")
        with ContinueDbSession(continue_engine) as continue_session:
            continuation_job = ContinueJob(
                project_id=project_id,
                chapter_id=chapter_id,
                job_type="draft_generate",
                status="failed",
                stage_message="生成失败",
                error_code="GENERATION_FAILED",
                max_attempts=1,
            )
            continue_session.add(continuation_job)
            continue_session.commit()
            continuation_job_id = continuation_job.id
            continue_job_service.save_generation_checkpoint(
                continue_session,
                continuation_job,
                continuation_prefix,
                "draft_failed",
            )

        with patch("app.llm.gateway.llm_gateway.chat_stream", fake_chat_stream):
            continuation_response = client.post(
                f"/api/chapters/{chapter_id}/draft/stream",
                params={"checkpoint_job_id": continuation_job_id},
            )
            assert continuation_response.status_code == 200, continuation_response.text
            assert "event: snapshot" in continuation_response.text
            assert continuation_prefix in continuation_response.text
            assert "event: done" in continuation_response.text

        continued_content = client.get(f"/api/chapters/{chapter_id}/content")
        assert continued_content.status_code == 200
        continued_text = continued_content.json()["content_md"]
        assert continuation_prefix in continued_text
        assert continued_text.count("林默走进废弃地铁站") == 1
        assert "他握紧妹妹留下的旧手机" in continued_text

        with patch("app.llm.gateway.llm_gateway.chat", fake_chat):
            review_response = client.post(f"/api/chapters/{chapter_id}/review")
            assert review_response.status_code == 200, review_response.text
            review = review_response.json()
            assert review["round_no"] == 1
            assert review["score"] == 72
            assert review["passed"] is False
            assert len(review["issues"]) == 2

        reviews_response = client.get(f"/api/chapters/{chapter_id}/reviews")
        assert reviews_response.status_code == 200
        assert len(reviews_response.json()) == 1

        with patch("app.llm.gateway.llm_gateway.chat_stream", fake_chat_stream):
            fix_response = client.post(f"/api/chapters/{chapter_id}/fix/stream")
            assert fix_response.status_code == 200, fix_response.text
            assert "event: done" in fix_response.text

        fix_active = client.get(f"/api/chapters/{chapter_id}/generation")
        assert fix_active.status_code == 200
        assert fix_active.json()["active"] is False

        fix_replay = client.get(f"/api/chapters/{chapter_id}/generation/stream")
        assert fix_replay.status_code == 200, fix_replay.text
        assert '"operation": "fix"' in fix_replay.text
        assert "event: snapshot" in fix_replay.text
        assert "event: done" in fix_replay.text

        fixed_content = client.get(f"/api/chapters/{chapter_id}/content")
        assert fixed_content.status_code == 200
        assert "旧手机" in fixed_content.json()["content_md"]

        fixed_versions = client.get(f"/api/chapters/{chapter_id}/versions").json()
        assert any(v["kind"] == "ai_fixed" for v in fixed_versions)

        fix_jobs = client.get(
            "/api/jobs",
            params={"chapter_id": chapter_id, "limit": 100},
        ).json()
        fix_generation_job = next(
            job for job in fix_jobs if job["job_type"] == "fix_generate"
        )
        assert fix_generation_job["status"] == "succeeded", fix_generation_job
        assert "version_id" in fix_generation_job["result_json"]

        reviews_after_fix = client.get(f"/api/chapters/{chapter_id}/reviews").json()
        assert reviews_after_fix[0]["fix_version_id"] is not None

        from app.database import Session as FixContinueDbSession, engine as fix_continue_engine
        from app.services import job_service as fix_continue_job_service

        fix_prefix = "修复中断片段：林默停在站台入口，听见隧道里传来电流声。"
        with FixContinueDbSession(fix_continue_engine) as fix_job_session:
            interrupted_fix_job = fix_continue_job_service.create_job(
                fix_job_session,
                project_id=project_id,
                chapter_id=chapter_id,
                job_type="fix_generate",
                input_data={"review_id": reviews_after_fix[0]["id"]},
            )
            interrupted_fix_job.status = "failed"
            interrupted_fix_job.error_code = "MODEL_STREAM_INTERRUPTED"
            fix_continue_job_service.save_generation_checkpoint(
                fix_job_session,
                interrupted_fix_job,
                fix_prefix,
                "fix_failed",
            )
            interrupted_fix_job_id = interrupted_fix_job.id

        wrong_type_response = client.post(
            f"/api/chapters/{chapter_id}/fix/stream",
            params={"checkpoint_job_id": chapter_id},
        )
        assert wrong_type_response.status_code == 404

        with patch("app.llm.gateway.llm_gateway.chat_stream", fake_chat_stream):
            fix_continue_response = client.post(
                f"/api/chapters/{chapter_id}/fix/stream",
                params={"checkpoint_job_id": interrupted_fix_job_id},
            )
            assert fix_continue_response.status_code == 200, fix_continue_response.text
            assert "event: snapshot" in fix_continue_response.text
            assert fix_prefix in fix_continue_response.text
            assert '"continued": true' in fix_continue_response.text

        continued_fix_content = client.get(f"/api/chapters/{chapter_id}/content")
        assert continued_fix_content.status_code == 200
        continued_fix_text = continued_fix_content.json()["content_md"]
        assert fix_prefix in continued_fix_text
        assert "旧手机" in continued_fix_text

        continued_fix_jobs = client.get(
            "/api/jobs",
            params={"chapter_id": chapter_id, "limit": 100},
        ).json()
        continued_fix_job = next(
            job
            for job in continued_fix_jobs
            if job["job_type"] == "fix_generate"
            and json.loads(job.get("result_json") or "{}").get(
                "continued_from_job_id"
            )
            == interrupted_fix_job_id
        )
        continued_fix_result = json.loads(continued_fix_job.get("result_json") or "{}")
        assert continued_fix_job["status"] == "succeeded"
        assert continued_fix_result["prefix_length"] == len(fix_prefix)
        assert continued_fix_result["continued_from_job_type"] == "fix_generate"

        auto_fix_prefix = "自动修复中断片段：林默把旧手机攥在掌心，屏幕的光映亮他的眼睛。"
        with FixContinueDbSession(fix_continue_engine) as auto_fix_job_session:
            interrupted_auto_fix_job = fix_continue_job_service.create_job(
                auto_fix_job_session,
                project_id=project_id,
                chapter_id=chapter_id,
                job_type="auto_fix_generate",
                input_data={"max_fix_rounds": 2, "fix_scope": "blocker_major"},
            )
            interrupted_auto_fix_job.status = "cancelled"
            fix_continue_job_service.save_generation_checkpoint(
                auto_fix_job_session,
                interrupted_auto_fix_job,
                auto_fix_prefix,
                "auto_fix_cancelled",
            )
            interrupted_auto_fix_job_id = interrupted_auto_fix_job.id

        with patch("app.llm.gateway.llm_gateway.chat_stream", fake_chat_stream):
            auto_continue_response = client.post(
                f"/api/chapters/{chapter_id}/fix/stream",
                params={"checkpoint_job_id": interrupted_auto_fix_job_id},
            )
            assert auto_continue_response.status_code == 200, auto_continue_response.text
            assert "event: snapshot" in auto_continue_response.text
            assert auto_fix_prefix in auto_continue_response.text

        auto_continued_content = client.get(f"/api/chapters/{chapter_id}/content")
        assert auto_continued_content.status_code == 200
        assert auto_fix_prefix in auto_continued_content.json()["content_md"]

        auto_continue_jobs = client.get(
            "/api/jobs",
            params={"chapter_id": chapter_id, "limit": 100},
        ).json()
        auto_continued_job = next(
            job
            for job in auto_continue_jobs
            if job["job_type"] == "fix_generate"
            and json.loads(job.get("result_json") or "{}").get(
                "continued_from_job_id"
            )
            == interrupted_auto_fix_job_id
        )
        auto_continue_result = json.loads(
            auto_continued_job.get("result_json") or "{}"
        )
        assert auto_continued_job["status"] == "succeeded"
        assert auto_continue_result["continued_from_job_type"] == "auto_fix_generate"

        search_response = client.get(
            f"/api/projects/{project_id}/search",
            params={"q": "废弃地铁站", "scope": "current"},
        )
        assert search_response.status_code == 200, search_response.text
        search_data = search_response.json()
        assert search_data["total"] >= 1
        assert search_data["items"][0]["chapter_id"] == chapter_id
        assert "废弃地铁站" in search_data["items"][0]["snippet"]

        version_search_response = client.get(
            f"/api/projects/{project_id}/search",
            params={"q": "旧手机", "scope": "versions", "limit": 20},
        )
        assert version_search_response.status_code == 200, version_search_response.text
        version_search_data = version_search_response.json()
        assert version_search_data["total"] >= 2
        assert {item["version_kind"] for item in version_search_data["items"]} >= {
            "ai_generated",
            "ai_fixed",
        }

        empty_search_response = client.get(
            f"/api/projects/{project_id}/search",
            params={"q": ""},
        )
        assert empty_search_response.status_code == 422

        with patch("app.llm.gateway.llm_gateway.chat", fake_chat):
            facts_response = client.post(f"/api/chapters/{chapter_id}/facts/extract")
            assert facts_response.status_code == 200, facts_response.text
            facts = facts_response.json()
            assert len(facts) == 2
            assert {item["event_type"] for item in facts} == {
                "state_change",
                "foreshadow_plant",
            }

        for fact in facts:
            confirm_response = client.post(f"/api/facts/{fact['id']}/confirm")
            assert confirm_response.status_code == 200, confirm_response.text
            assert confirm_response.json()["status"] == "confirmed"

        confirmed_response = client.get(
            f"/api/projects/{project_id}/facts",
            params={"status": "confirmed"},
        )
        assert confirmed_response.status_code == 200
        assert len(confirmed_response.json()) == 2

        fact_ids = {item["id"] for item in facts}
        with patch("app.llm.gateway.llm_gateway.chat", fake_chat):
            duplicate_response = client.post(
                f"/api/chapters/{chapter_id}/facts/extract"
            )
            assert duplicate_response.status_code == 200, duplicate_response.text
            duplicate_facts = duplicate_response.json()
            assert len(duplicate_facts) == 2
            assert {item["id"] for item in duplicate_facts} == fact_ids
            assert all(item["status"] == "confirmed" for item in duplicate_facts)

        rejected_fact_id = facts[0]["id"]
        reject_response = client.post(f"/api/facts/{rejected_fact_id}/reject")
        assert reject_response.status_code == 200
        assert reject_response.json()["status"] == "rejected"

        with patch("app.llm.gateway.llm_gateway.chat", fake_chat):
            rejected_reextract_response = client.post(
                f"/api/chapters/{chapter_id}/facts/extract"
            )
            assert rejected_reextract_response.status_code == 200
            rejected_reextract_facts = rejected_reextract_response.json()
            assert len(rejected_reextract_facts) == 2
            rejected_match = next(
                item
                for item in rejected_reextract_facts
                if item["id"] == rejected_fact_id
            )
            assert rejected_match["status"] == "rejected"
            assert sum(
                item["content"] == facts[0]["content"]
                for item in rejected_reextract_facts
            ) == 1

        restore_response = client.post(f"/api/facts/{rejected_fact_id}/confirm")
        assert restore_response.status_code == 200
        assert restore_response.json()["status"] == "confirmed"

        overview_response = client.get(
            f"/api/projects/{project_id}/continuity/overview"
        )
        assert overview_response.status_code == 200, overview_response.text
        overview = overview_response.json()
        assert overview["entity_count"] == 1
        assert overview["open_foreshadow_count"] == 1
        assert overview["foreshadows"][0]["title"] == "妹妹的异常短信"
        assert overview["foreshadows"][0]["status"] == "open"

        from app.database import Session as DbSession, engine
        from app.models import Chapter as ChapterModel
        from app.models import ChapterVersion as ChapterVersionModel
        from app.services.fact_service import (
            _query_terms,
            build_continuity_bundle,
            build_continuity_context,
            build_continuity_overview,
            search_history_excerpts,
        )

        with DbSession(engine) as db_session:
            db_chapter = db_session.get(ChapterModel, chapter_id)
            context = build_continuity_context(db_session, project_id, db_chapter)
            assert "废弃地铁站" in context
            assert "实体状态卡" in context
            assert "未回收伏笔" in context
            assert "妹妹的异常短信" in context

            stale_overview = build_continuity_overview(
                db_session,
                project_id,
                current_chapter_no=10,
                stale_chapter_gap=8,
            )
            assert stale_overview["stale_foreshadow_count"] == 1
            assert stale_overview["foreshadows"][0]["needs_reminder"] is True

            budget_bundle = build_continuity_bundle(
                db_session,
                project_id,
                db_chapter,
                max_chars=1200,
            )
            assert budget_bundle["stats"]["max_chars"] == 1200
            assert budget_bundle["stats"]["total_chars"] <= 1200
            assert "实体状态卡" in budget_bundle["context"]

            older_chapter = ChapterModel(
                project_id=project_id,
                chapter_no=-1,
                title="旧钥匙",
                status="draft_ready",
            )
            nearby_chapter = ChapterModel(
                project_id=project_id,
                chapter_no=0,
                title="近章结尾",
                status="draft_ready",
            )
            db_session.add_all([older_chapter, nearby_chapter])
            db_session.commit()
            db_session.refresh(older_chapter)
            db_session.refresh(nearby_chapter)

            db_session.add_all(
                [
                    ChapterVersionModel(
                        chapter_id=older_chapter.id,
                        version_no=1,
                        kind="ai_generated",
                        content_md=(
                            "雨夜里，林默把黄铜钥匙塞进外套内袋。"
                            "钥匙边缘的刻痕和妹妹旧手机上的纹路完全一致。"
                        ),
                        content_hash="smoke-old-key",
                    ),
                    ChapterVersionModel(
                        chapter_id=nearby_chapter.id,
                        version_no=1,
                        kind="ai_generated",
                        content_md="近章只保留普通结尾，用来占用上一章结尾位置，不参与旧片段检索。",
                        content_hash="smoke-nearby-tail",
                    ),
                ]
            )
            db_session.commit()

            excerpt_result = search_history_excerpts(
                db_session,
                project_id,
                db_chapter,
                _query_terms("黄铜钥匙的刻痕"),
                "黄铜钥匙的刻痕",
            )
            assert excerpt_result["scanned_chapters"] >= 1
            assert excerpt_result["lines"]
            assert any("黄铜钥匙" in line for line in excerpt_result["lines"])

            excerpt_bundle = build_continuity_bundle(
                db_session,
                project_id,
                db_chapter,
                max_chars=2400,
            )
            assert excerpt_bundle["stats"]["history_candidates"] >= 1
            assert "相关历史正文片段" in excerpt_bundle["context"]

        context_api = client.get(f"/api/chapters/{chapter_id}/context").json()
        assert context_api["context_stats"]["total_chars"] <= 6000

        manual_response = client.post(
            f"/api/projects/{project_id}/facts",
            json={
                "chapter_id": chapter_id,
                "event_type": "state_change",
                "entity_type": "item",
                "entity_name": "黄铜钥匙",
                "content": "林默在第二章前一直持有地铁站储物柜的黄铜钥匙。",
            },
        )
        assert manual_response.status_code == 201, manual_response.text
        manual_fact = manual_response.json()
        assert manual_fact["source"] == "manual"
        assert manual_fact["status"] == "confirmed"

        context_response = client.get(f"/api/chapters/{chapter_id}/context")
        assert context_response.status_code == 200
        assert "黄铜钥匙" in context_response.json()["continuity_context"]

        update_response = client.patch(
            f"/api/facts/{manual_fact['id']}",
            json={"content": "林默把黄铜钥匙挂在妹妹的旧手机上。"},
        )
        assert update_response.status_code == 200, update_response.text
        assert "旧手机" in update_response.json()["content"]

        disposable_response = client.post(
            f"/api/projects/{project_id}/facts",
            json={
                "chapter_id": chapter_id,
                "event_type": "fact",
                "content": "这条事实将被删除。",
            },
        )
        assert disposable_response.status_code == 201
        delete_response = client.delete(
            f"/api/facts/{disposable_response.json()['id']}"
        )
        assert delete_response.status_code == 204
        project_facts = client.get(f"/api/projects/{project_id}/facts").json()
        assert all(item["content"] != "这条事实将被删除。" for item in project_facts)

        with patch("app.llm.gateway.llm_gateway.chat", fake_chat), patch(
            "app.llm.gateway.llm_gateway.chat_stream", fake_chat_stream
        ):
            auto_response = client.post(
                f"/api/chapters/{chapter_id}/auto-fix/stream",
                params={"max_fix_rounds": 1},
            )
            assert auto_response.status_code == 200, auto_response.text
            stream_text = auto_response.text
            assert "event: review" in stream_text
            assert "event: fix_saved" in stream_text
            assert "max_fix_rounds_reached" in stream_text

        auto_active = client.get(f"/api/chapters/{chapter_id}/generation")
        assert auto_active.status_code == 200
        assert auto_active.json()["active"] is False

        auto_replay = client.get(f"/api/chapters/{chapter_id}/generation/stream")
        assert auto_replay.status_code == 200, auto_replay.text
        assert '"operation": "auto_fix"' in auto_replay.text
        assert "event: review" in auto_replay.text
        assert "event: fix_start" in auto_replay.text
        assert "event: fix_saved" in auto_replay.text
        assert "event: snapshot" in auto_replay.text
        assert "max_fix_rounds_reached" in auto_replay.text

        auto_reviews = client.get(f"/api/chapters/{chapter_id}/reviews").json()
        assert len(auto_reviews) >= 3
        assert any(review["fix_version_id"] for review in auto_reviews)

        auto_jobs = client.get(
            "/api/jobs",
            params={"chapter_id": chapter_id, "limit": 100},
        ).json()
        auto_generation_jobs = [
            job for job in auto_jobs if job["job_type"] == "auto_fix_generate"
        ]
        assert auto_generation_jobs
        assert auto_generation_jobs[0]["status"] == "succeeded", auto_generation_jobs[0]
        assert "max_fix_rounds_reached" in auto_generation_jobs[0]["result_json"]

        auto_job_events = client.get(
            f"/api/jobs/{auto_generation_jobs[0]['id']}/events"
        )
        assert auto_job_events.status_code == 200, auto_job_events.text
        assert "event: review" in auto_job_events.text
        assert "event: fix_saved" in auto_job_events.text
        assert "event: done" in auto_job_events.text
        assert "event: delta" not in auto_job_events.text

        with patch("app.llm.gateway.llm_gateway.chat", fake_chat):
            policy_response = client.post(
                f"/api/chapters/{chapter_id}/auto-fix/stream",
                params={"max_fix_rounds": 2, "fix_scope": "blocker_only"},
            )
            assert policy_response.status_code == 200, policy_response.text
            policy_stream = policy_response.text
            assert "event: fix_skipped" in policy_stream
            assert "fix_policy_skip" in policy_stream
            assert "event: fix_start" not in policy_stream
            assert '"skipped_issue_count": 2' in policy_stream

        invalid_scope_response = client.post(
            f"/api/chapters/{chapter_id}/auto-fix/stream",
            params={"fix_scope": "invalid"},
        )
        assert invalid_scope_response.status_code == 422

        idle_cancel_response = client.post(
            f"/api/chapters/{chapter_id}/generation/cancel"
        )
        assert idle_cancel_response.status_code == 200
        assert idle_cancel_response.json()["cancelled"] is False

        from app.services import generation_control

        cancel_token = generation_control.register("cancel-smoke", "test")
        assert cancel_token is not None
        assert generation_control.register("cancel-smoke", "test") is None
        assert generation_control.request_cancel("cancel-smoke") is cancel_token
        try:
            cancel_token.raise_if_cancelled()
            raise AssertionError("取消令牌应当抛出异常")
        except generation_control.GenerationCancelled:
            pass
        finally:
            generation_control.unregister("cancel-smoke", cancel_token)

        from app.database import Session as DbSession, engine
        from app.models import Chapter as RecoveryChapter, Job as PersistedJob
        from app.services import job_service as persisted_job_service

        with DbSession(engine) as db_session:
            interrupted_job = PersistedJob(
                project_id=project_id,
                chapter_id=chapter_id,
                job_type="draft_generate",
                status="running",
                progress=35,
                stage_message="正在生成正文",
                max_attempts=1,
            )
            blueprint_interrupted_job = PersistedJob(
                project_id=project_id,
                chapter_id=chapter_id,
                job_type="blueprint_generate",
                status="queued",
                progress=0,
                stage_message="等待生成蓝图",
                input_json=json.dumps(
                    {
                        "previous_blueprint_status": "empty",
                        "previous_chapter_status": "planned",
                    }
                ),
                max_attempts=1,
            )
            recovery_chapter = db_session.get(RecoveryChapter, chapter_id)
            recovery_chapter.blueprint_status = "generating"
            recovery_chapter.status = "blueprint_generating"
            db_session.add(interrupted_job)
            db_session.add(blueprint_interrupted_job)
            db_session.add(recovery_chapter)
            db_session.commit()
            interrupted_job_id = interrupted_job.id
            blueprint_job_id = blueprint_interrupted_job.id

            persisted_job_service.save_generation_checkpoint(
                db_session,
                interrupted_job,
                "未完成的正文片段，等待恢复。",
                "draft_streaming",
            )

            interrupted_count = persisted_job_service.mark_interrupted_jobs(db_session)
            assert interrupted_count >= 2
            db_session.refresh(interrupted_job)
            db_session.refresh(blueprint_interrupted_job)
            db_session.refresh(recovery_chapter)
            assert interrupted_job.status == "failed"
            assert interrupted_job.error_code == "SERVER_RESTARTED"
            assert interrupted_job.finished_at is not None
            assert blueprint_interrupted_job.status == "failed"
            assert recovery_chapter.blueprint_status == "empty"
            assert recovery_chapter.status == "planned"

            interrupted_events = persisted_job_service.list_events(
                db_session, interrupted_job_id
            )
            assert any(event.event_type == "error" for event in interrupted_events)
            assert any(
                "SERVER_RESTARTED" in event.data_json
                for event in interrupted_events
            )
            checkpoint = persisted_job_service.get_generation_checkpoint(interrupted_job)
            assert checkpoint is not None
            assert "未完成的正文片段" in checkpoint["content"]
            assert interrupted_job.has_checkpoint is True

            succeeded_checkpoint_job = PersistedJob(
                project_id=project_id,
                chapter_id=chapter_id,
                job_type="draft_generate",
                status="running",
                max_attempts=1,
            )
            db_session.add(succeeded_checkpoint_job)
            db_session.commit()
            persisted_job_service.save_generation_checkpoint(
                db_session, succeeded_checkpoint_job, "完成后应清理", "draft_streaming"
            )
            persisted_job_service.mark_succeeded(
                db_session, succeeded_checkpoint_job, {"version_no": 99}
            )
            assert (
                persisted_job_service.get_generation_checkpoint(
                    succeeded_checkpoint_job
                )
                is None
            )

            blueprint_events = persisted_job_service.list_events(
                db_session, blueprint_job_id
            )
            blueprint_error = next(
                event for event in blueprint_events if event.event_type == "error"
            )
            assert '"chapter_state_restored": true' in blueprint_error.data_json

            # 重新生成已批准蓝图时中断，应恢复为批准前状态而不是降级成草稿。
            recovery_chapter.blueprint_status = "generating"
            recovery_chapter.status = "blueprint_generating"
            approved_blueprint_job = PersistedJob(
                project_id=project_id,
                chapter_id=chapter_id,
                job_type="blueprint_generate",
                status="running",
                input_json=json.dumps(
                    {
                        "previous_blueprint_status": "approved",
                        "previous_chapter_status": "ready_for_draft",
                    }
                ),
            )
            assert (
                persisted_job_service._restore_interrupted_blueprint_chapter(
                    db_session, approved_blueprint_job
                )
                is True
            )
            assert recovery_chapter.blueprint_status == "approved"
            assert recovery_chapter.status == "ready_for_draft"

            # 即使任务记录缺失，启动扫描也应恢复孤儿生成状态。
            recovery_chapter.blueprint_status = "generating"
            recovery_chapter.status = "blueprint_generating"
            db_session.add(recovery_chapter)
            db_session.commit()
            recovered_count = (
                persisted_job_service.recover_interrupted_blueprint_chapters(db_session)
            )
            assert recovered_count >= 1
            db_session.refresh(recovery_chapter)
            assert recovery_chapter.blueprint_status == "draft"
            assert recovery_chapter.status == "draft_ready"

            # 恢复主冒烟流程后续依赖的蓝图和正文状态。
            recovery_chapter.blueprint_status = "approved"
            recovery_chapter.status = "draft_ready"
            db_session.add(recovery_chapter)
            db_session.commit()

        checkpoint_response = client.get(
            f"/api/jobs/{interrupted_job_id}/checkpoint"
        )
        assert checkpoint_response.status_code == 200, checkpoint_response.text
        checkpoint_data = checkpoint_response.json()
        assert "未完成的正文片段" in checkpoint_data["content"]
        assert checkpoint_data["phase"] == "draft_streaming"

        job_list_response = client.get(
            f"/api/jobs",
            params={"chapter_id": chapter_id, "limit": 50},
        )
        assert job_list_response.status_code == 200
        interrupted_job_read = next(
            job
            for job in job_list_response.json()
            if job["id"] == interrupted_job_id
        )
        assert interrupted_job_read["has_checkpoint"] is True
        assert interrupted_job_read["checkpoint_meta"] is not None
        assert interrupted_job_read["checkpoint_meta"]["length"] >= len(
            "未完成的正文片段，等待恢复。"
        )
        assert "content" not in interrupted_job_read["checkpoint_meta"]

        discard_response = client.delete(f"/api/jobs/{interrupted_job_id}/checkpoint")
        assert discard_response.status_code == 200, discard_response.text
        discarded_job = discard_response.json()
        assert discarded_job["has_checkpoint"] is False
        assert discarded_job["checkpoint_meta"] is None

        discarded_checkpoint_response = client.get(
            f"/api/jobs/{interrupted_job_id}/checkpoint"
        )
        assert discarded_checkpoint_response.status_code == 404

        discard_again_response = client.delete(
            f"/api/jobs/{interrupted_job_id}/checkpoint"
        )
        assert discard_again_response.status_code == 404

        discard_events = client.get(f"/api/jobs/{interrupted_job_id}/event-records")
        assert discard_events.status_code == 200
        assert any(
            event["event_type"] == "checkpoint_discarded"
            for event in discard_events.json()
        )

        missing_checkpoint_response = client.get(
            f"/api/jobs/{blueprint_job_id}/checkpoint"
        )
        assert missing_checkpoint_response.status_code == 404

        review_config_response = client.put(
            f"/api/projects/{project_id}/review-config",
            json={
                "focus_categories": ["character", "invalid_dimension"],
                "ignored_categories": ["pacing", "character"],
                "severity_overrides": {
                    "character": "blocker",
                    "pacing": "invalid_level",
                    "unknown": "major",
                },
                "extra_instruction": "重点检查人物动机是否可信。",
            },
        )
        assert review_config_response.status_code == 200, review_config_response.text
        review_config = review_config_response.json()["config"]
        assert review_config["template_id"] == "custom"
        assert review_config["focus_categories"] == ["character"]
        assert review_config["ignored_categories"] == ["pacing"]
        assert review_config["severity_overrides"] == {"character": "blocker"}
        assert "人物动机" in review_config["extra_instruction"]

        captured_review_messages = []

        async def capturing_review_chat(messages, **kwargs):
            captured_review_messages.extend(messages)
            return await fake_chat(messages, **kwargs)

        with patch("app.llm.gateway.llm_gateway.chat", capturing_review_chat):
            filtered_review_response = client.post(
                f"/api/chapters/{chapter_id}/review"
            )
            assert filtered_review_response.status_code == 200, filtered_review_response.text
            filtered_review = filtered_review_response.json()
            assert all(issue["category"] != "pacing" for issue in filtered_review["issues"])
            character_issue = next(
                issue
                for issue in filtered_review["issues"]
                if issue["category"] == "character"
            )
            assert character_issue["severity"] == "blocker"
            assert filtered_review["passed"] is False
            assert any(
                "重点检查人物动机是否可信" in message["content"]
                for message in captured_review_messages
            )
            assert any(
                "人物动机类问题按“阻断”处理" in message["content"]
                for message in captured_review_messages
            )

        template_list_response = client.get(
            f"/api/projects/{project_id}/review-config"
        )
        assert template_list_response.status_code == 200
        template_payload = template_list_response.json()
        assert any(item["id"] == "continuity_guard" for item in template_payload["templates"])
        continuity_template = next(
            item
            for item in template_payload["templates"]
            if item["id"] == "continuity_guard"
        )

        template_apply_response = client.put(
            f"/api/projects/{project_id}/review-config",
            json={
                "template_id": continuity_template["id"],
                "focus_categories": continuity_template["focus_categories"],
                "ignored_categories": continuity_template["ignored_categories"],
                "extra_instruction": continuity_template["extra_instruction"],
            },
        )
        assert template_apply_response.status_code == 200, template_apply_response.text
        applied_config = template_apply_response.json()["config"]
        assert applied_config["template_id"] == "continuity_guard"
        assert applied_config["focus_categories"] == [
            "continuity",
            "foreshadow",
            "character",
        ]
        assert applied_config["severity_overrides"] == {
            "continuity": "blocker",
            "foreshadow": "major",
        }

        explicit_empty_template_response = client.put(
            f"/api/projects/{project_id}/review-config",
            json={
                "template_id": "continuity_guard",
                "focus_categories": continuity_template["focus_categories"],
                "ignored_categories": continuity_template["ignored_categories"],
                "severity_overrides": {},
                "extra_instruction": continuity_template["extra_instruction"],
            },
        )
        assert explicit_empty_template_response.status_code == 200
        explicit_empty_config = explicit_empty_template_response.json()["config"]
        assert explicit_empty_config["severity_overrides"] == {}
        assert explicit_empty_config["template_id"] == "custom"

        # 恢复模板默认策略，避免影响后续任务。
        client.put(
            f"/api/projects/{project_id}/review-config",
            json={
                "template_id": continuity_template["id"],
                "focus_categories": continuity_template["focus_categories"],
                "ignored_categories": continuity_template["ignored_categories"],
                "severity_overrides": continuity_template["severity_overrides"],
                "extra_instruction": continuity_template["extra_instruction"],
            },
        )

        retry_chapter = client.post(
            f"/api/chapters/project/{project_id}",
            json={"chapter_no": 2, "title": "重试章节"},
        )
        assert retry_chapter.status_code == 201, retry_chapter.text
        retry_chapter_id = retry_chapter.json()["id"]

        blueprint_calls = {"count": 0}

        async def flaky_blueprint_chat(messages, **kwargs):
            is_blueprint = "施工蓝图" in messages[0]["content"]
            if is_blueprint and blueprint_calls["count"] == 0:
                blueprint_calls["count"] += 1
                raise RuntimeError("模拟模型临时不可用")
            if is_blueprint:
                blueprint_calls["count"] += 1
            return await fake_chat(messages, **kwargs)

        with patch("app.llm.gateway.llm_gateway.chat", flaky_blueprint_chat):
            generate_response = client.post(
                f"/api/chapters/{retry_chapter_id}/blueprint/generate"
            )
            assert generate_response.status_code == 202, generate_response.text
            retry_job_id = generate_response.json()["id"]

            job_status = None
            for _ in range(40):
                job_response = client.get(f"/api/jobs/{retry_job_id}")
                job_status = job_response.json()["status"]
                if job_status in {"failed", "succeeded"}:
                    break
                time.sleep(0.05)

            assert job_status == "failed", job_response.text

            retry_response = client.post(f"/api/jobs/{retry_job_id}/retry")
            assert retry_response.status_code == 202, retry_response.text

            for _ in range(40):
                retried_job = client.get(f"/api/jobs/{retry_job_id}").json()
                if retried_job["status"] in {"failed", "succeeded"}:
                    break
                time.sleep(0.05)

            assert retried_job["status"] == "succeeded", retried_job
            retry_blueprint = client.get(
                f"/api/chapters/{retry_chapter_id}/blueprint"
            ).json()
            assert retry_blueprint["blueprint_status"] == "draft"

        from app.database import Session as DbSession, engine
        from app.models import Job as JobModel

        with DbSession(engine) as db_session:
            queued_job = JobModel(
                project_id=project_id,
                chapter_id=retry_chapter_id,
                job_type="blueprint_generate",
                status="queued",
                input_json=json.dumps(
                    {
                        "previous_blueprint_status": "draft",
                        "previous_chapter_status": "blueprint_waiting_user",
                    }
                ),
            )
            db_session.add(queued_job)
            db_session.commit()
            queued_job_id = queued_job.id

        cancel_response = client.post(f"/api/jobs/{queued_job_id}/cancel")
        assert cancel_response.status_code == 200, cancel_response.text
        assert cancel_response.json()["status"] == "cancelled"

        cancel_again = client.post(f"/api/jobs/{queued_job_id}/cancel")
        assert cancel_again.status_code == 409

        retry_cancelled = client.post(f"/api/jobs/{queued_job_id}/retry")
        assert retry_cancelled.status_code == 409

        restored_chapter = client.get(f"/api/chapters/{retry_chapter_id}").json()
        assert restored_chapter["status"] == "blueprint_waiting_user"

        history_response = client.get(
            "/api/jobs",
            params={"chapter_id": retry_chapter_id, "limit": 20},
        )
        assert history_response.status_code == 200, history_response.text
        history = history_response.json()
        assert len(history) == 2
        assert {item["status"] for item in history} == {"succeeded", "cancelled"}
        assert all(item["max_attempts"] >= 1 for item in history)

        project_history = client.get(
            "/api/jobs",
            params={"project_id": project_id, "limit": 100},
        )
        assert project_history.status_code == 200
        assert any(item["id"] == retry_job_id for item in project_history.json())

        json_export = client.get(
            f"/api/projects/{project_id}/export",
            params={"format": "json"},
        )
        assert json_export.status_code == 200, json_export.text
        assert "attachment" in json_export.headers["content-disposition"]
        backup = json_export.json()
        assert backup["export_format"] == "doubao_writing_full_backup"
        assert backup["project"]["id"] == project_id
        assert len(backup["chapters"]) >= 2
        assert backup["chapter_versions"]
        assert backup["fact_events"]
        assert backup["chapter_reviews"]
        assert backup["jobs"]

        markdown_export = client.get(
            f"/api/projects/{project_id}/export",
            params={"format": "markdown"},
        )
        assert markdown_export.status_code == 200, markdown_export.text
        markdown_text = markdown_export.text
        assert "# 蓝图闭环测试" in markdown_text
        assert "## L1 总纲" in markdown_text
        assert "### 第 1 章 深夜通知" in markdown_text
        assert "废弃地铁站" in markdown_text

        invalid_export = client.get(
            f"/api/projects/{project_id}/export",
            params={"format": "pdf"},
        )
        assert invalid_export.status_code == 422

        import_response = client.post(
            "/api/projects/import",
            files={
                "file": (
                    "backup.json",
                    json_export.content,
                    "application/json",
                )
            },
        )
        assert import_response.status_code == 201, import_response.text
        imported = import_response.json()
        imported_project = imported["project"]
        imported_id = imported_project["id"]
        assert imported_id != project_id
        assert imported_project["title"] == "蓝图闭环测试（导入副本）"
        assert imported["counts"]["chapters"] >= 2
        assert imported["counts"]["chapter_versions"]
        assert imported["counts"]["fact_events"]

        imported_chapters = client.get(f"/api/chapters/project/{imported_id}").json()
        assert any(item["chapter_no"] == 1 for item in imported_chapters)
        imported_first_id = next(
            item["id"] for item in imported_chapters if item["chapter_no"] == 1
        )
        imported_content = client.get(
            f"/api/chapters/{imported_first_id}/content"
        ).json()
        assert "废弃地铁站" in (imported_content["content_md"] or "")

        imported_facts = client.get(f"/api/projects/{imported_id}/facts").json()
        assert imported_facts
        assert all(item["project_id"] == imported_id for item in imported_facts)

        bad_import = client.post(
            "/api/projects/import",
            files={"file": ("bad.json", b'{"export_format": "wrong"}', "application/json")},
        )
        assert bad_import.status_code == 400

        manuscript_text = (
            "作者的话：这是一段很短的说明，应被忽略。\n\n"
            "# 第一章 初入地铁站\n"
            "林默走进废弃地铁站，旧手机在掌心微微震动。\n\n"
            "站台尽头的灯忽明忽暗，广播里传来模糊的女声。\n\n"
            "第二章 追踪黑影\n"
            "他循着脚步声进入换乘通道，墙上的箭头指向不存在的出口。\n"
        )
        before_chapters = client.get(f"/api/chapters/project/{project_id}").json()
        next_chapter_no = max(item["chapter_no"] for item in before_chapters) + 1

        manuscript_preview = client.post(
            f"/api/projects/{project_id}/manuscript/preview",
            files={
                "file": (
                    "测试小说.md",
                    manuscript_text.encode("utf-8"),
                    "text/markdown",
                )
            },
        )
        assert manuscript_preview.status_code == 200, manuscript_preview.text
        preview_data = manuscript_preview.json()
        assert preview_data["detected_count"] == 2, preview_data
        assert preview_data["start_chapter_no"] == next_chapter_no
        assert all(item["excerpt"] for item in preview_data["chapters"])

        manuscript_import = client.post(
            f"/api/projects/{project_id}/manuscript/import",
            files={
                "file": (
                    "测试小说.md",
                    manuscript_text.encode("utf-8"),
                    "text/markdown",
                )
            },
        )
        assert manuscript_import.status_code == 201, manuscript_import.text
        manuscript_data = manuscript_import.json()
        assert manuscript_data["imported_count"] == 2, manuscript_data
        assert [item["chapter_no"] for item in manuscript_data["chapters"]] == [
            next_chapter_no,
            next_chapter_no + 1,
        ]
        assert "初入地铁站" in manuscript_data["chapters"][0]["title"]
        assert manuscript_data["chapters"][0]["word_count"] > 0

        imported_chapter_id = manuscript_data["chapters"][0]["chapter_id"]
        imported_content = client.get(f"/api/chapters/{imported_chapter_id}/content")
        assert imported_content.status_code == 200, imported_content.text
        imported_payload = imported_content.json()
        assert "旧手机" in imported_payload["content_md"]
        imported_chapter = client.get(f"/api/chapters/{imported_chapter_id}")
        assert imported_chapter.status_code == 200, imported_chapter.text
        assert imported_chapter.json()["status"] == "draft_ready"

        empty_import = client.post(
            f"/api/projects/{project_id}/manuscript/import",
            files={"file": ("empty.txt", b"   \n", "text/plain")},
        )
        assert empty_import.status_code == 400, empty_import.text

        merge_target = client.post(
            f"/api/chapters/project/{project_id}",
            json={"title": "合并目标章"},
        )
        assert merge_target.status_code == 201, merge_target.text
        merge_target_id = merge_target.json()["id"]
        merge_source = client.post(
            f"/api/chapters/project/{project_id}",
            json={"title": "被误拆的后半章"},
        )
        assert merge_source.status_code == 201, merge_source.text
        merge_source_id = merge_source.json()["id"]

        client.put(
            f"/api/chapters/{merge_target_id}/content",
            json={"content_md": "前半段正文。", "label": "手动保存"},
        )
        client.put(
            f"/api/chapters/{merge_source_id}/content",
            json={"content_md": "后半段正文。", "label": "手动保存"},
        )

        lock_merge_target = client.put(
            f"/api/chapters/{merge_target_id}/lock",
            json={"locked": True},
        )
        assert lock_merge_target.status_code == 200, lock_merge_target.text
        blocked_target_merge = client.post(
            f"/api/chapters/{merge_source_id}/merge-into/{merge_target_id}"
        )
        assert blocked_target_merge.status_code == 409, blocked_target_merge.text
        unlock_merge_target = client.put(
            f"/api/chapters/{merge_target_id}/lock",
            json={"locked": False},
        )
        assert unlock_merge_target.status_code == 200, unlock_merge_target.text

        lock_merge_source = client.put(
            f"/api/chapters/{merge_source_id}/lock",
            json={"locked": True},
        )
        assert lock_merge_source.status_code == 200, lock_merge_source.text
        blocked_source_merge = client.post(
            f"/api/chapters/{merge_source_id}/merge-into/{merge_target_id}"
        )
        assert blocked_source_merge.status_code == 409, blocked_source_merge.text
        unlock_merge_source = client.put(
            f"/api/chapters/{merge_source_id}/lock",
            json={"locked": False},
        )
        assert unlock_merge_source.status_code == 200, unlock_merge_source.text
        assert client.get(f"/api/chapters/{merge_source_id}").status_code == 200
        assert client.get(f"/api/chapters/{merge_target_id}").status_code == 200

        from sqlmodel import Session as MergeDbSession, select as merge_db_select

        from app.database import engine as merge_db_engine
        from app.models import FactEvent as MergeFactEvent

        with MergeDbSession(merge_db_engine) as db:
            db.add(
                MergeFactEvent(
                    project_id=project_id,
                    chapter_id=merge_source_id,
                    event_type="fact",
                    content="合并迁移事实",
                )
            )
            db.commit()

        merge_response = client.post(
            f"/api/chapters/{merge_source_id}/merge-into/{merge_target_id}"
        )
        assert merge_response.status_code == 200, merge_response.text
        merge_data = merge_response.json()
        assert merge_data["target_chapter_id"] == merge_target_id
        assert merge_data["version_no"] == 2

        merged_content = client.get(f"/api/chapters/{merge_target_id}/content").json()
        assert "前半段正文" in merged_content["content_md"]
        assert "被误拆的后半章" in merged_content["content_md"]
        assert "后半段正文" in merged_content["content_md"]
        assert client.get(f"/api/chapters/{merge_source_id}").status_code == 404

        rename_response = client.patch(
            f"/api/chapters/{merge_target_id}",
            json={"title": "合并后的新标题"},
        )
        assert rename_response.status_code == 200, rename_response.text
        assert rename_response.json()["title"] == "合并后的新标题"

        blank_rename = client.patch(
            f"/api/chapters/{merge_target_id}",
            json={"title": "   "},
        )
        assert blank_rename.status_code == 400, blank_rename.text

        with MergeDbSession(merge_db_engine) as db:
            migrated_fact = db.exec(
                merge_db_select(MergeFactEvent).where(
                    MergeFactEvent.project_id == project_id,
                    MergeFactEvent.content == "合并迁移事实",
                )
            ).first()
            assert migrated_fact is not None
            assert migrated_fact.chapter_id == merge_target_id
            assert migrated_fact.chapter_version_id is None

        delete_chapter = client.post(
            f"/api/chapters/project/{project_id}",
            json={"title": "待删除章节"},
        )
        assert delete_chapter.status_code == 201, delete_chapter.text
        delete_chapter_id = delete_chapter.json()["id"]
        save_deletable = client.put(
            f"/api/chapters/{delete_chapter_id}/content",
            json={"content_md": "这是一个稍后删除的测试章节。", "label": "手动保存"},
        )
        assert save_deletable.status_code == 200, save_deletable.text

        lock_deletable = client.put(
            f"/api/chapters/{delete_chapter_id}/lock",
            json={"locked": True},
        )
        assert lock_deletable.status_code == 200, lock_deletable.text
        blocked_delete = client.delete(f"/api/chapters/{delete_chapter_id}")
        assert blocked_delete.status_code == 409, blocked_delete.text
        assert client.get(f"/api/chapters/{delete_chapter_id}").status_code == 200
        unlock_deletable = client.put(
            f"/api/chapters/{delete_chapter_id}/lock",
            json={"locked": False},
        )
        assert unlock_deletable.status_code == 200, unlock_deletable.text

        from sqlmodel import Session as DbSession, select as db_select

        from app.database import engine as db_engine
        from app.models import FactEvent as DbFactEvent, Job as DbJob

        with DbSession(db_engine) as db:
            db.add(
                DbFactEvent(
                    project_id=project_id,
                    chapter_id=delete_chapter_id,
                    event_type="fact",
                    content="删除测试事实",
                )
            )
            deletable_job = DbJob(
                project_id=project_id,
                chapter_id=delete_chapter_id,
                job_type="draft_generate",
                status="succeeded",
            )
            db.add(deletable_job)
            db.commit()
            deletable_job_id = deletable_job.id

        delete_response = client.delete(f"/api/chapters/{delete_chapter_id}")
        assert delete_response.status_code == 200, delete_response.text
        assert delete_response.json()["deleted"] is True

        missing_chapter = client.get(f"/api/chapters/{delete_chapter_id}")
        assert missing_chapter.status_code == 404
        assert client.get(f"/api/chapters/{delete_chapter_id}/versions").json() == []
        assert client.get(f"/api/chapters/{delete_chapter_id}/facts").json() == []

        with DbSession(db_engine) as db:
            remaining_fact = db.exec(
                db_select(DbFactEvent).where(
                    DbFactEvent.chapter_id == delete_chapter_id
                )
            ).first()
            assert remaining_fact is None
            retained_job = db.get(DbJob, deletable_job_id)
            assert retained_job is not None
            assert retained_job.chapter_id is None

        restore_chapter = client.post(
            f"/api/chapters/project/{project_id}",
            json={"title": "版本恢复测试"},
        )
        assert restore_chapter.status_code == 201, restore_chapter.text
        restore_chapter_id = restore_chapter.json()["id"]

        first_version = client.put(
            f"/api/chapters/{restore_chapter_id}/content",
            json={"content_md": "第一版正文。", "label": "第一版"},
        )
        assert first_version.status_code == 200, first_version.text
        first_version_data = first_version.json()

        second_version = client.put(
            f"/api/chapters/{restore_chapter_id}/content",
            json={"content_md": "第二版覆盖正文。", "label": "第二版"},
        )
        assert second_version.status_code == 200, second_version.text

        lock_restore_chapter = client.put(
            f"/api/chapters/{restore_chapter_id}/lock",
            json={"locked": True},
        )
        assert lock_restore_chapter.status_code == 200, lock_restore_chapter.text
        blocked_restore = client.post(
            f"/api/chapters/{restore_chapter_id}/versions/"
            f"{first_version_data['id']}/restore"
        )
        assert blocked_restore.status_code == 409, blocked_restore.text

        unlock_restore_chapter = client.put(
            f"/api/chapters/{restore_chapter_id}/lock",
            json={"locked": False},
        )
        assert unlock_restore_chapter.status_code == 200, unlock_restore_chapter.text

        version_detail = client.get(
            f"/api/chapters/{restore_chapter_id}/versions/{first_version_data['id']}"
        )
        assert version_detail.status_code == 200, version_detail.text
        assert version_detail.json()["content_md"] == "第一版正文。"

        missing_version_detail = client.get(
            f"/api/chapters/{restore_chapter_id}/versions/missing-version"
        )
        assert missing_version_detail.status_code == 404, missing_version_detail.text

        missing_restore = client.post(
            f"/api/chapters/{restore_chapter_id}/versions/missing-version/restore"
        )
        assert missing_restore.status_code == 404, missing_restore.text

        restore_response = client.post(
            f"/api/chapters/{restore_chapter_id}/versions/"
            f"{first_version_data['id']}/restore"
        )
        assert restore_response.status_code == 200, restore_response.text
        restored_version = restore_response.json()
        assert restored_version["version_no"] == 3
        assert restored_version["kind"] == "manual_save"
        assert restored_version["label"] == "恢复自 v1"
        assert restored_version["content_md"] == "第一版正文。"

        restored_content = client.get(f"/api/chapters/{restore_chapter_id}/content")
        assert restored_content.status_code == 200
        assert restored_content.json()["content_md"] == "第一版正文。"
        assert restored_content.json()["version_id"] == restored_version["id"]

        restore_versions = client.get(
            f"/api/chapters/{restore_chapter_id}/versions"
        ).json()
        assert [version["version_no"] for version in restore_versions] == [3, 2, 1]

        recap_older = client.post(
            f"/api/chapters/project/{project_id}",
            json={"title": "更早章节回顾"},
        )
        assert recap_older.status_code == 201, recap_older.text
        recap_older_id = recap_older.json()["id"]
        save_older_recap = client.patch(
            f"/api/chapters/{recap_older_id}",
            json={"recap": "林默将青霜剑谱藏入旧手机夹层，尚未告知同伴。"},
        )
        assert save_older_recap.status_code == 200, save_older_recap.text

        recap_previous = client.post(
            f"/api/chapters/project/{project_id}",
            json={"title": "回顾注入上一章"},
        )
        assert recap_previous.status_code == 201, recap_previous.text
        recap_previous_id = recap_previous.json()["id"]
        save_previous_content = client.put(
            f"/api/chapters/{recap_previous_id}/content",
            json={"content_md": "林默握紧玄铁令牌，身后的地铁站入口缓缓关闭。"},
        )
        assert save_previous_content.status_code == 200, save_previous_content.text

        async def fake_recap_chat(messages, **kwargs):
            assert "章节回顾整理器" in messages[0]["content"]
            return (
                "```markdown\n- 林默在废弃地铁站获得玄铁令牌。\n- 地铁站入口关闭，他已无退路。\n```",
                {"prompt_tokens": 80, "completion_tokens": 60},
            )

        with patch("app.llm.gateway.llm_gateway.chat", fake_recap_chat):
            generate_recap = client.post(
                f"/api/chapters/{recap_previous_id}/recap/generate"
            )
        assert generate_recap.status_code == 200, generate_recap.text
        generated_recap = generate_recap.json()
        assert "玄铁令牌" in generated_recap["recap"]
        assert generated_recap["prompt_version"] == "recap_v1"
        assert generated_recap["version_id"] is not None
        assert client.get(f"/api/chapters/{recap_previous_id}").json()["recap"] is None

        recap_text = "林默在废弃地铁站获得刻有妹妹记号的玄铁令牌。"
        save_recap = client.patch(
            f"/api/chapters/{recap_previous_id}",
            json={"recap": recap_text},
        )
        assert save_recap.status_code == 200, save_recap.text
        assert save_recap.json()["recap"] == recap_text

        recap_next = client.post(
            f"/api/chapters/project/{project_id}",
            json={"title": "回顾注入下一章"},
        )
        assert recap_next.status_code == 201, recap_next.text
        recap_next_id = recap_next.json()["id"]

        context_response = client.get(f"/api/chapters/{recap_next_id}/context")
        assert context_response.status_code == 200, context_response.text
        context_data = context_response.json()
        assert "玄铁令牌" in context_data["continuity_context"]
        assert "青霜剑谱" in context_data["continuity_context"]
        assert context_data["context_stats"]["previous_recap_included"] is True
        assert context_data["context_stats"]["recent_recap_included"] >= 1

        clear_recap = client.patch(
            f"/api/chapters/{recap_previous_id}",
            json={"recap": "   "},
        )
        assert clear_recap.status_code == 200, clear_recap.text
        assert clear_recap.json()["recap"] is None

        empty_update = client.patch(
            f"/api/chapters/{recap_previous_id}",
            json={},
        )
        assert empty_update.status_code == 400, empty_update.text

        empty_recap_chapter = client.post(
            f"/api/chapters/project/{project_id}",
            json={"title": "无正文回顾章节"},
        )
        assert empty_recap_chapter.status_code == 201, empty_recap_chapter.text
        empty_recap_response = client.post(
            f"/api/chapters/{empty_recap_chapter.json()['id']}/recap/generate"
        )
        assert empty_recap_response.status_code == 400, empty_recap_response.text

        batch_project = client.post(
            "/api/projects",
            json={"title": "批量回顾测试", "genre": "测试"},
        )
        assert batch_project.status_code == 201, batch_project.text
        batch_project_id = batch_project.json()["id"]
        batch_chapter_ids = []

        for index, content in enumerate(
            [
                "第一章正文：林默进入地铁站。",
                "第二章正文：林默发现玄铁令牌。",
                "第三章正文：这一章已有回顾。",
            ],
            start=1,
        ):
            chapter_response = client.post(
                f"/api/chapters/project/{batch_project_id}",
                json={"title": f"批量第{index}章"},
            )
            assert chapter_response.status_code == 201, chapter_response.text
            chapter_id = chapter_response.json()["id"]
            batch_chapter_ids.append(chapter_id)
            save_response = client.put(
                f"/api/chapters/{chapter_id}/content",
                json={"content_md": content, "label": "手动保存"},
            )
            assert save_response.status_code == 200, save_response.text

        existing_recap = client.patch(
            f"/api/chapters/{batch_chapter_ids[2]}",
            json={"recap": "已有回顾，不应被批量覆盖。"},
        )
        assert existing_recap.status_code == 200, existing_recap.text

        empty_batch_chapter = client.post(
            f"/api/chapters/project/{batch_project_id}",
            json={"title": "批量空章节"},
        )
        assert empty_batch_chapter.status_code == 201, empty_batch_chapter.text

        with patch("app.llm.gateway.llm_gateway.chat", fake_recap_chat):
            batch_job, batch_events = run_batch_recap_job(client, batch_project_id)
        assert batch_job["status"] == "succeeded", batch_job
        assert "event: start" in batch_events
        assert "event: done" in batch_events

        done_data = parse_sse_done(batch_events)
        assert done_data["generated"] == 2, done_data
        assert done_data["failed"] == 0, done_data
        assert done_data["skipped_existing"] == 1, done_data
        assert done_data["skipped_empty"] == 1, done_data

        batch_chapters = client.get(
            f"/api/chapters/project/{batch_project_id}"
        ).json()
        recaps_by_id = {item["id"]: item["recap"] for item in batch_chapters}
        assert "玄铁令牌" in recaps_by_id[batch_chapter_ids[1]]
        assert recaps_by_id[batch_chapter_ids[2]] == "已有回顾，不应被批量覆盖。"

        failure_project = client.post(
            "/api/projects",
            json={"title": "批量回顾失败隔离测试", "genre": "测试"},
        )
        assert failure_project.status_code == 201, failure_project.text
        failure_project_id = failure_project.json()["id"]
        failure_chapter_ids = []

        for index, content in enumerate(
            [
                "失败隔离标记：这一章会模拟模型异常。",
                "正常章节：林默带着玄铁令牌离开。",
            ],
            start=1,
        ):
            chapter_response = client.post(
                f"/api/chapters/project/{failure_project_id}",
                json={"title": f"失败隔离第{index}章"},
            )
            assert chapter_response.status_code == 201, chapter_response.text
            chapter_id = chapter_response.json()["id"]
            failure_chapter_ids.append(chapter_id)
            save_response = client.put(
                f"/api/chapters/{chapter_id}/content",
                json={"content_md": content, "label": "手动保存"},
            )
            assert save_response.status_code == 200, save_response.text

        failure_attempts = {"count": 0}

        async def flaky_recap_chat(messages, **kwargs):
            if "失败隔离标记" in messages[-1]["content"]:
                failure_attempts["count"] += 1
                if failure_attempts["count"] == 1:
                    raise RuntimeError("模拟模型临时失败")
            return await fake_recap_chat(messages, **kwargs)

        with patch("app.llm.gateway.llm_gateway.chat", flaky_recap_chat):
            failure_job, failure_events = run_batch_recap_job(
                client, failure_project_id
            )

        assert failure_job["status"] == "succeeded", failure_job
        assert '"status": "failed"' in failure_events
        failure_done = parse_sse_done(failure_events)
        assert failure_done["generated"] == 1, failure_done
        assert failure_done["failed"] == 1, failure_done

        with patch("app.llm.gateway.llm_gateway.chat", fake_recap_chat):
            retry_job, retry_events = run_batch_recap_job(
                client, failure_project_id
            )
        retry_done = parse_sse_done(retry_events)
        assert retry_job["status"] == "succeeded", retry_job
        assert retry_done["generated"] == 1, retry_done
        assert retry_done["failed"] == 0, retry_done
        assert retry_done["skipped_existing"] == 1, retry_done

        failure_chapters = client.get(
            f"/api/chapters/project/{failure_project_id}"
        ).json()
        failure_recaps = {
            item["id"]: item["recap"] for item in failure_chapters
        }
        assert "玄铁令牌" in failure_recaps[failure_chapter_ids[0]]
        assert "玄铁令牌" in failure_recaps[failure_chapter_ids[1]]

        overwrite_project = client.post(
            "/api/projects",
            json={"title": "批量回顾覆盖测试", "genre": "测试"},
        )
        assert overwrite_project.status_code == 201, overwrite_project.text
        overwrite_project_id = overwrite_project.json()["id"]
        overwrite_chapter = client.post(
            f"/api/chapters/project/{overwrite_project_id}",
            json={"title": "覆盖测试章"},
        )
        assert overwrite_chapter.status_code == 201, overwrite_chapter.text
        overwrite_chapter_id = overwrite_chapter.json()["id"]
        overwrite_content = client.put(
            f"/api/chapters/{overwrite_chapter_id}/content",
            json={"content_md": "覆盖模式正文：林默打开新的密匣。", "label": "手动保存"},
        )
        assert overwrite_content.status_code == 200, overwrite_content.text
        old_recap = client.patch(
            f"/api/chapters/{overwrite_chapter_id}",
            json={"recap": "旧回顾，覆盖模式下应被替换。"},
        )
        assert old_recap.status_code == 200, old_recap.text

        async def overwrite_recap_chat(messages, **kwargs):
            assert "覆盖模式正文" in messages[-1]["content"]
            return (
                "- 林默打开密匣并发现新的线索。",
                {"prompt_tokens": 60, "completion_tokens": 40},
            )

        with patch("app.llm.gateway.llm_gateway.chat", overwrite_recap_chat):
            overwrite_job, overwrite_events = run_batch_recap_job(
                client,
                overwrite_project_id,
                {"overwrite": "true"},
            )

        assert overwrite_job["status"] == "succeeded", overwrite_job
        overwrite_done = parse_sse_done(overwrite_events)
        assert overwrite_done["generated"] == 1, overwrite_done
        assert overwrite_done["failed"] == 0, overwrite_done

        overwritten_chapters = client.get(
            f"/api/chapters/project/{overwrite_project_id}"
        ).json()
        overwritten_recap = overwritten_chapters[0]["recap"] or ""
        assert "密匣" in overwritten_recap
        assert "旧回顾" not in overwritten_recap

        with patch("app.llm.gateway.llm_gateway.chat", fake_recap_chat):
            skip_job, skip_events = run_batch_recap_job(
                client, overwrite_project_id
            )
        assert skip_job["status"] == "succeeded", skip_job
        skip_done = parse_sse_done(skip_events)
        assert skip_done["generated"] == 0, skip_done
        assert skip_done["skipped_existing"] == 1, skip_done

    print("BLUEPRINT_FLOW_OK")


if __name__ == "__main__":
    main()
