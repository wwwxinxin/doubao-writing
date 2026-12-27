"""本轮 7 项借鉴优化的后端冒烟测试（临时 SQLite，不访问真实模型）。

覆盖：提示词注册表 / 统一生成参数与网关限流参数 / 审稿前置检查与修复视图裁剪 /
章节功能类型与节奏统计 / 动态账本 GC / 任务兜底回收 / 发布校验 dry-run+备份+SHA256。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_optimizations_smoke.db"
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
from sqlmodel import Session, SQLModel, select  # noqa: E402

from app.agents.draft_agent import DEFAULT_SYSTEM_PROMPT as DRAFT_DEFAULT  # noqa: E402
from app.database import engine  # noqa: E402
from app.llm.gateway import llm_gateway  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, FactEvent, Job, Project, PromptOverride, SettingEntry  # noqa: E402
from app.services import (  # noqa: E402
    fact_service,
    generation_settings_service,
    job_service,
    ledger_gc_service,
    precheck_service,
    prompt_registry_service,
    review_service,
    rhythm_service,
)

import release_check  # noqa: E402

SQLModel.metadata.create_all(engine)
client = TestClient(app)


def _ok(response, status=200):
    assert response.status_code == status, f"{response.status_code}: {response.text}"
    return response.json()


def test_prompts():
    data = _ok(client.get("/api/prompts"))
    assert data["stats"]["total"] == 17, data["stats"]
    assert data["stats"]["groups"] >= 5
    assert all(item["default_text"].strip() for item in data["items"])
    draft = next(item for item in data["items"] if item["id"] == "draft_system")
    assert draft["effective_text"] == DRAFT_DEFAULT

    # 覆盖保存 + 生效 + 停用回退默认
    custom = DRAFT_DEFAULT + "\n补充：保持短句和克制冷峻的悬疑笔调。"
    updated = _ok(client.put("/api/prompts/draft_system", json={"content": custom, "enabled": True}))
    assert updated["is_custom"] is True
    assert updated["effective_text"] == custom
    assert prompt_registry_service.get_prompt("draft_system", DRAFT_DEFAULT) == custom

    disabled = _ok(client.put("/api/prompts/draft_system", json={"content": custom, "enabled": False}))
    assert disabled["disabled"] is True
    assert prompt_registry_service.get_prompt("draft_system", DRAFT_DEFAULT) == DRAFT_DEFAULT

    bad = client.put("/api/prompts/draft_system", json={"content": custom + " {undefined_placeholder}"})
    assert bad.status_code == 400 and "未定义占位符" in bad.json()["detail"]
    bad2 = client.put("/api/prompts/draft_system", json={"content": "只有左花括号 {"})
    assert bad2.status_code == 400 and "花括号" in bad2.json()["detail"]

    reset = _ok(client.post("/api/prompts/draft_system/reset"))
    assert reset["is_overridden"] is False and reset["enabled"] is True
    assert prompt_registry_service.get_prompt("draft_system", DRAFT_DEFAULT) == DRAFT_DEFAULT

    _ok(client.put("/api/prompts/fix_system", json={"content": "临时覆盖"}))
    reset_all = _ok(client.post("/api/prompts/reset-all"))
    assert reset_all["stats"]["overridden"] == 0 and reset_all["stats"]["disabled"] == 0

    # 代码默认提示词升级：旧库默认快照跟随更新；真正自定义的覆盖保留
    with Session(engine) as session:
        row = session.exec(select(PromptOverride).where(PromptOverride.prompt_id == "draft_system")).first()
        assert row is not None
        row.default_text = "旧版本默认提示词"
        row.override_text = "旧版本默认提示词"
        row.label = "旧标签"
        session.add(row)
        session.commit()
        prompt_registry_service.reset_prompt_cache()
        prompt_registry_service.ensure_prompt_snapshots(session)
        session.refresh(row)
        assert row.default_text == DRAFT_DEFAULT
        assert row.override_text == "", "与旧默认相同的覆盖应在升级时清理"
        assert row.label == "正文生成"

        custom = DRAFT_DEFAULT + "\n保留我的自定义要求。"
        row.default_text = "旧版本默认提示词"
        row.override_text = custom
        session.add(row)
        session.commit()
        prompt_registry_service.reset_prompt_cache()
        prompt_registry_service.ensure_prompt_snapshots(session)
        session.refresh(row)
        assert row.default_text == DRAFT_DEFAULT
        assert row.override_text == custom
    _ok(client.post("/api/prompts/reset-all"))


def test_generation_settings():
    data = _ok(client.get("/api/generation-settings"))
    assert data["config"]["max_output_tokens"] == 12000
    assert data["stats"]["is_default"] is True

    payload = {
        "config": {
            "max_output_tokens": 16000,
            "concurrency": 3,
            "timeout_seconds": 300,
            "chapter_min_words": 2000,
            "chapter_max_words": 4000,
            "context_token_limit": 5000,
            "repair_view_chars": 6000,
            "context_max_entities": 12,
            "context_max_foreshadows": 16,
            "precheck_enabled": True,
            "precheck_forbidden_words": "空气仿佛凝固\n测试禁用词",
            "precheck_meta_phrases": "作为AI\n以下是正文",
            "precheck_title_max_chars": 24,
            "precheck_foreshadow_plant_quota": 2,
            "overrides": [
                {"scope": "provider", "match": "127.0.0.1", "values": {"max_output_tokens": 8000, "timeout_seconds": 240}},
                {"scope": "model", "match": "mock-model", "values": {"concurrency": 4, "timeout_seconds": 120}},
            ],
        }
    }
    saved = _ok(client.put("/api/generation-settings", json=payload))
    assert saved["config"]["max_output_tokens"] == 16000
    assert saved["config"]["precheck_forbidden_words"] == ["空气仿佛凝固", "测试禁用词"]
    effective = saved["effective"]
    assert effective["max_output_tokens"] == 8000, effective
    assert effective["concurrency"] == 4, effective
    assert effective["timeout_seconds"] == 120, effective
    assert saved["stats"]["override_count"] == 2
    assert saved["stats"]["matched_override_count"] == 2
    assert generation_settings_service.get_main_output_tokens() == 8000
    assert generation_settings_service.get_runtime_context_chars() == 5000
    assert generation_settings_service.get_repair_view_chars() == 6000
    tokens, timeout, concurrency = llm_gateway._runtime_limits(20000)
    assert (tokens, timeout, concurrency) == (8000, 120.0, 4), (tokens, timeout, concurrency)
    tokens2, _, _ = llm_gateway._runtime_limits(1000)
    assert tokens2 == 1000

    bad = client.put("/api/generation-settings", json={"config": {"concurrency": 99}})
    assert bad.status_code == 400
    bad2 = client.put("/api/generation-settings", json={"config": {"chapter_min_words": 5000, "chapter_max_words": 3000}})
    assert bad2.status_code == 400
    bad3 = client.put("/api/generation-settings", json={"config": {"overrides": [{"scope": "provider", "match": "x", "values": {"bad_key": 1}}]}})
    assert bad3.status_code == 400
    # 严格整数校验：小数、无穷、NaN 都不能 500 或被静默截断
    for field_name, bad_value in (
        ("concurrency", "1.9"),
        ("concurrency", "inf"),
        ("concurrency", "nan"),
        ("timeout_seconds", "1.5"),
        ("timeout_seconds", "1e400"),
        ("max_output_tokens", True),
    ):
        resp = client.put("/api/generation-settings", json={"config": {field_name: bad_value}})
        assert resp.status_code == 400, (field_name, bad_value, resp.status_code, resp.text)
    # JSON 大数 1e400 在服务端会被解析为 inf，也必须返回 400 而不是 500
    resp_inf = client.put(
        "/api/generation-settings",
        content='{"config": {"timeout_seconds": 1e400}}',
        headers={"Content-Type": "application/json"},
    )
    assert resp_inf.status_code == 400, (resp_inf.status_code, resp_inf.text)
    # 整数值浮点与布尔字符串仍可正确保存
    ok_float = _ok(client.put("/api/generation-settings", json={"config": {"concurrency": 3.0, "timeout_seconds": "240.0"}}))
    assert ok_float["config"]["concurrency"] == 3 and ok_float["config"]["timeout_seconds"] == 240
    bool_str = _ok(client.put("/api/generation-settings", json={"config": {"precheck_enabled": "false"}}))
    assert bool_str["config"]["precheck_enabled"] is False
    assert client.put("/api/generation-settings", json={"config": {"precheck_enabled": "maybe"}}).status_code == 400
    # 词表边界：非字符串元素拒绝；元叙述词条按 60 字上限提示
    assert client.put("/api/generation-settings", json={"config": {"precheck_forbidden_words": [123]}}).status_code == 400
    meta_too_long = client.put("/api/generation-settings", json={"config": {"precheck_meta_phrases": ["字" * 61]}})
    assert meta_too_long.status_code == 400 and "最多 60 字" in meta_too_long.json()["detail"], meta_too_long.text
    # 单条覆盖只改章节最小字数，也不能超过全局最大字数
    conflict = client.put("/api/generation-settings", json={"config": {"overrides": [{"scope": "provider", "match": "x", "values": {"chapter_min_words": 5000}}]}})
    assert conflict.status_code == 400 and "章节最小字数" in conflict.json()["detail"], conflict.text

    reset = _ok(client.post("/api/generation-settings/reset"))
    assert reset["stats"]["is_default"] is True
    assert reset["effective"]["max_output_tokens"] == 12000
    tokens, timeout, concurrency = llm_gateway._runtime_limits(20000)
    assert tokens == 12000 and concurrency == 2
    assert generation_settings_service.get_runtime_context_chars() == 6000


def test_structure_rhythm_and_precheck():
    project = _ok(client.post("/api/projects", json={"title": "优化测试书", "genre": "悬疑"}), 201)
    pid = project["id"]
    chapters = []
    for no in (1, 2, 3):
        chapter = _ok(client.post(f"/api/chapters/project/{pid}", json={"chapter_no": no, "title": f"第{no}个夜晚"}), 201)
        chapters.append(chapter)

    # 连续 3 章推进章 -> 节奏提醒
    for chapter in chapters:
        bp = {"title": chapter["title"], "summary": "推进主线调查", "function_type": "advance"}
        saved = _ok(client.put(f"/api/chapters/{chapter['id']}/blueprint", json={"blueprint": bp}))
        assert saved["blueprint"]["function_type"] == "advance"
    overview = _ok(client.get(f"/api/projects/{pid}/overview"))
    assert overview["rhythm"]["counts"]["advance"] == 3
    assert any(w["code"] == "consecutive_advance" for w in overview["rhythm"]["warnings"])
    assert any(todo["key"] == "rhythm" for todo in overview["todos"])
    assert overview["chapters"][0]["function_type"] == "advance"

    # 改成推进、呼吸、呼吸 -> 呼吸提醒
    _ok(client.put(f"/api/chapters/{chapters[1]['id']}/blueprint", json={"blueprint": {"summary": "回落", "function_type": "呼吸章"}}))
    _ok(client.put(f"/api/chapters/{chapters[2]['id']}/blueprint", json={"blueprint": {"summary": "日常", "function_type": "breath"}}))
    overview = _ok(client.get(f"/api/projects/{pid}/overview"))
    codes = [w["code"] for w in overview["rhythm"]["warnings"]]
    assert "consecutive_breath" in codes and "consecutive_advance" not in codes, codes
    assert rhythm_service.normalize_function_type("advance（推进章）") == "advance"
    assert rhythm_service.normalize_function_type("不存在的类型") == ""

    # 蓝图 function_type 非法值归一化为空串
    saved = _ok(client.put(f"/api/chapters/{chapters[0]['id']}/blueprint", json={"blueprint": {"summary": "布局", "function_type": "unknown_kind"}}))
    assert saved["blueprint"]["function_type"] == ""
    _ok(client.put(f"/api/chapters/{chapters[0]['id']}/blueprint", json={"blueprint": {"summary": "布局", "function_type": "advance"}}))

    # 审稿前置检查：标题前缀、伏笔未配对、配额超限、禁用词、元叙述
    bp = {
        "title": "第1章 第1个夜晚",
        "summary": "测试",
        "foreshadow_ops": [
            {"operation": "plant", "foreshadow_key": "k1", "content": "埋一"},
            {"operation": "plant", "foreshadow_key": "k2", "content": "埋二"},
            {"operation": "plant", "foreshadow_key": "k3", "content": "埋三"},
            {"operation": "plant", "foreshadow_key": "k4", "content": "埋四"},
            {"operation": "recover", "foreshadow_key": "missing", "content": "回收不存在"},
        ],
    }
    _ok(client.put(f"/api/chapters/{chapters[0]['id']}/blueprint", json={"blueprint": bp}))
    with Session(engine) as session:
        proj_obj = session.get(Project, pid)
        chapter_obj = session.get(Chapter, chapters[0]["id"])
        draft = "作为AI，我根据蓝图生成正文。空气仿佛凝固，他不由自主地回头。\n\"chapter_end_hook\": \"x\""
        result = precheck_service.run_prechecks(session, proj_obj, chapter_obj, draft, bp)
    codes = {issue["code"] for issue in result["issues"]}
    assert "foreshadow_id_unmatched" in codes, codes
    assert "foreshadow_plant_quota" in codes, codes
    assert "title_number_prefix" in codes, codes
    assert "forbidden_word:空气仿佛凝固" in codes, codes
    assert any(code.startswith("meta_") for code in codes), codes
    major_issues = [issue for issue in result["issues"] if issue["severity"] in {"major", "blocker"}]
    assert major_issues and all(issue["source"] == "precheck" for issue in result["issues"])

    normalized = {"score": 90, "passed": True, "issues": [], "summary": "模型认为通过"}
    merged = review_service.merge_precheck_issues(normalized, result["issues"])
    assert merged["passed"] is False
    assert "本地前置检查发现" in merged["summary"]
    assert len(merged["issues"]) == len(result["issues"])

    big_review = {
        "score": 60,
        "passed": False,
        "summary": "很长" * 2000,
        "issues": [
            {"severity": "major" if i % 2 else "minor", "category": "prose", "description": "描述" * 300, "evidence": "证据" * 200, "suggestion": "建议" * 200}
            for i in range(30)
        ],
    }
    trimmed = review_service.build_fix_review_view(big_review, 1200)
    assert len(json.dumps(trimmed, ensure_ascii=False)) <= 1200

    # 重复标题检查不应依赖“章节号恰好出现在标题里”
    with Session(engine) as session:
        proj_obj = session.get(Project, pid)
        chapter2 = session.get(Chapter, chapters[1]["id"])
        dup_result = precheck_service.run_prechecks(
            session,
            proj_obj,
            chapter2,
            "正文从场景开始。",
            {"title": "第1个夜晚"},
        )
        dup_codes = {issue["code"] for issue in dup_result["issues"]}
        assert "title_duplicate" in dup_codes, dup_codes

    # 先前章节蓝图的 plant 可作为后续章节 advance/payoff 的已知伏笔，
    # 即使尚未提取事实也不应误报“未配对”；payoff 与 recover 等价。
    prior_bp = {
        "title": "钟楼",
        "summary": "发现旧钟",
        "foreshadow_ops": [
            {"operation": "plant", "content": "旧钟停在十一点四十七分，与 1998 年船难时间有关"}
        ],
    }
    _ok(client.put(f"/api/chapters/{chapters[0]['id']}/blueprint", json={"blueprint": prior_bp}))
    next_bp = {
        "title": "潮汐名单",
        "summary": "核对潮汐",
        "foreshadow_ops": [
            {"operation": "advance", "content": "旧钟停摆时间与潮汐夜相关"},
            {"operation": "plant", "content": "名单背面写着父亲名字"},
        ],
    }
    _ok(client.put(f"/api/chapters/{chapters[1]['id']}/blueprint", json={"blueprint": next_bp}))
    with Session(engine) as session:
        proj_obj = session.get(Project, pid)
        chapter2 = session.get(Chapter, chapters[1]["id"])
        follow = precheck_service.run_prechecks(
            session, proj_obj, chapter2, "正文从场景开始。", next_bp
        )
    follow_codes = {issue["code"] for issue in follow["issues"]}
    assert "foreshadow_id_unmatched" not in follow_codes, follow_codes
    assert follow["stats"]["foreshadow"]["matched_count"] == 1, follow["stats"]["foreshadow"]
    assert follow["stats"]["foreshadow"]["blueprint_known_before_chapter"] >= 1
    assert precheck_service._op_name({"operation": "payoff"}) == "recover"

    # 关闭前置检查后不返回问题
    _ok(client.put("/api/generation-settings", json={"config": {"precheck_enabled": False}}))
    with Session(engine) as session:
        result_off = precheck_service.run_prechecks(session, proj_obj, chapter_obj, draft, bp)
    assert result_off["enabled"] is False and result_off["issues"] == []
    _ok(client.post("/api/generation-settings/reset"))
    return pid, chapters


def test_ledger_gc(pid, chapters):
    ch1, ch2, ch3 = chapters[0]["id"], chapters[1]["id"], chapters[2]["id"]
    # 让进度到第 10 章，以便触发长期离场角色
    ch10 = _ok(client.post(f"/api/chapters/project/{pid}", json={"chapter_no": 10, "title": "第十章"}), 201)
    with Session(engine) as session:
        obj = session.get(Chapter, ch10["id"])
        obj.word_count = 800
        session.add(obj)
        session.commit()

    def fact(payload):
        return _ok(client.post(f"/api/projects/{pid}/facts", json=payload), 201)

    rejected = fact({"event_type": "fact", "entity_type": "item", "entity_name": "旧钥匙", "content": "旧钥匙可以打开地下室", "chapter_id": ch1})
    _ok(client.post(f"/api/facts/{rejected['id']}/reject"))
    threat = fact({"event_type": "fact", "entity_type": "threat", "entity_name": "黑潮", "content": "黑潮已被彻底击退，封锁解除。", "chapter_id": ch2})
    plant = fact({"event_type": "foreshadow_plant", "foreshadow_title": "铜铃", "foreshadow_key": "fs_bell", "entity_name": "铜铃", "content": "祠堂梁上挂着不会响的铜铃", "chapter_id": ch1})
    recover = fact({"event_type": "foreshadow_recover", "foreshadow_title": "铜铃", "foreshadow_key": "fs_bell", "entity_name": "铜铃", "content": "主角摇响铜铃，真相大白", "chapter_id": ch2})
    _ok(client.patch(f"/api/facts/{recover['id']}", json={"content": "主角摇响铜铃，回收铜铃线索"}))

    resolved_good = fact({"event_type": "fact", "entity_type": "threat", "entity_name": "旧敌", "content": "旧敌已被彻底消灭，残部瓦解。", "chapter_id": ch2})
    # 否定语境不能被当成已解决
    neg_threat = fact({"event_type": "fact", "entity_type": "threat", "entity_name": "灰潮", "content": "灰潮尚未解决，仍在逼近港口。", "chapter_id": ch2})
    # 同一威胁先解决、后再次出现：以最新事实为准，不算已解决
    revived_old = fact({"event_type": "fact", "entity_type": "threat", "entity_name": "白塔", "content": "白塔已被摧毁。", "chapter_id": ch1})
    revived_new = fact({"event_type": "fact", "entity_type": "threat", "entity_name": "白塔", "content": "白塔重新出现，开始重新集结。", "chapter_id": ch2})
    with Session(engine) as session:
        old_time = datetime.now(timezone.utc) - timedelta(minutes=5)
        for fact_id, created in ((revived_old["id"], old_time), (revived_new["id"], old_time + timedelta(minutes=1))):
            row = session.get(FactEvent, fact_id)
            row.created_at = created
            session.add(row)
        session.commit()
    assert ledger_gc_service._is_threat_resolved(FactEvent(project_id=pid, entity_type="threat", entity_name="x", content="威胁尚未被彻底解决。")) is False
    assert ledger_gc_service._is_threat_resolved(FactEvent(project_id=pid, entity_type="threat", entity_name="x", content="威胁无法消除，仍在蔓延。")) is False
    assert ledger_gc_service._is_threat_resolved(FactEvent(project_id=pid, entity_type="threat", entity_name="x", content="威胁已被击退，但很快卷土重来。")) is False
    assert ledger_gc_service._is_threat_resolved(FactEvent(project_id=pid, entity_type="threat", entity_name="x", content="黑潮已被彻底击退，封锁解除。")) is True

    entry = _ok(client.post(f"/api/projects/{pid}/settings-library/entries", json={"category": "character", "name": "老陈", "summary": "老船夫", "status": "active"}), 201)
    _ok(client.post(f"/api/projects/{pid}/character-states", json={"entry_id": entry["id"], "status": "inactive", "chapter_no": 1, "summary": "离开码头"}), 201)

    preview = _ok(client.get(f"/api/projects/{pid}/ledger-gc/preview?stale_gap=8"))
    cands = preview["candidates"]
    assert cands["rejected_facts"]["count"] == 1, preview
    assert cands["recovered_foreshadows"]["count"] == 1, preview
    assert cands["inactive_characters"]["count"] == 1, cands["inactive_characters"]
    assert cands["resolved_threats"]["count"] == 2, cands["resolved_threats"]
    resolved_names = {item["name"] for item in cands["resolved_threats"]["items"]}
    assert resolved_names == {"黑潮", "旧敌"}, resolved_names
    assert preview["total_actions"] == 5
    assert preview["active"]["threats"] == 2, preview["active"]

    applied = _ok(client.post(f"/api/projects/{pid}/ledger-gc/apply", json={"actions": ["rejected_facts", "recovered_foreshadows", "inactive_characters", "resolved_threats"], "stale_gap": 8}))
    counts = applied["applied"]
    assert counts["rejected_facts"] == 1
    assert counts["recovered_foreshadows"] == 1 and counts["recovered_foreshadow_events"] == 2
    assert counts["inactive_characters"] == 1
    assert counts["resolved_threats"] == 2 and counts["resolved_threat_events"] == 2
    after = applied["preview"]
    assert after["total_actions"] == 0, after
    assert after["archived"]["facts"] >= 5
    assert after["archived"]["characters"] == 1
    assert after["active"]["characters"] == 0
    assert after["active"]["threats"] == 2, after["active"]
    # 未解决/重新出现的威胁组不能被一并归档
    with Session(engine) as session:
        for fact_id in (neg_threat["id"], revived_old["id"], revived_new["id"], resolved_good["id"]):
            row = session.get(FactEvent, fact_id)
            assert row.status in {"confirmed", "archived"}, (fact_id, row.status)
        assert session.get(FactEvent, neg_threat["id"]).status == "confirmed"
        assert session.get(FactEvent, revived_old["id"]).status == "confirmed"
        assert session.get(FactEvent, revived_new["id"]).status == "confirmed"
        assert session.get(FactEvent, resolved_good["id"]).status == "archived"

    archived = _ok(client.get(f"/api/projects/{pid}/facts?status=archived"))
    archived_ids = {item["id"] for item in archived}
    assert {rejected["id"], threat["id"], plant["id"], recover["id"]} <= archived_ids
    with Session(engine) as session:
        rejected_fact = session.get(FactEvent, rejected["id"])
        assert rejected_fact.status == "archived"
        payload = json.loads(rejected_fact.payload_json)
        assert payload["archive_reason"] == "rejected_fact" and payload["archive_history"]
        # 归档事实不进入连续性上下文
        ctx = fact_service.build_continuity_context(session, pid, session.get(Chapter, ch10["id"]))
        text = ctx.get("text", "") if isinstance(ctx, dict) else str(ctx)
        assert "旧钥匙可以打开地下室" not in text
        assert "黑潮已被彻底击退" not in text
        char_entry = session.get(SettingEntry, entry["id"])
        assert char_entry.status == "archived"
    # 归档后仍可恢复确认；设置统计与角色状态过滤归档条目
    restored = _ok(client.post(f"/api/facts/{rejected['id']}/confirm"))
    assert restored["status"] == "confirmed"
    overview_after = _ok(client.get(f"/api/projects/{pid}/overview"))
    assert overview_after["settings"]["archived_entry_count"] == 1
    assert overview_after["settings"]["active_entry_count"] == 0
    tracker = _ok(client.get(f"/api/projects/{pid}/character-states"))
    assert tracker["stats"]["archived_count"] == 1
    assert all(char["name"] != "老陈" for char in tracker["characters"])
    export = client.get(f"/api/projects/{pid}/facts/export?status=archived")
    assert export.status_code == 200 and "已归档（GC）" in export.text or "已归档" in export.text
    # 恢复后清理：把恢复确认的旧钥匙重新归档，验证手动归档接口
    _ok(client.post(f"/api/facts/{rejected['id']}/archive"))


def test_job_watchdog():
    job_service.clear_active_job_registry()
    with Session(engine) as session:
        project = session.exec(select(Project)).first()
        assert project is not None
        pid = project.id
        chapter = session.exec(select(Chapter).where(Chapter.project_id == pid)).first()
        assert chapter is not None

        # 1) 活跃任务心跳续租，不应被误杀
        active = job_service.create_job(session, project_id=pid, chapter_id=chapter.id, job_type="draft_generate", input_data={})
        job_service.mark_running(session, active, "正在写")
        future = datetime.now(timezone.utc) + timedelta(hours=2)
        result = job_service.reap_stale_jobs(session, now=future)
        session.refresh(active)
        assert active.status == "running", result
        assert active.lease_until is not None
        job_service.mark_failed(session, active, "测试结束", "TEST_CLEANUP")

        # 2) 租约过期的孤儿 running 任务被回收并写事件
        orphan = job_service.create_job(session, project_id=pid, chapter_id=chapter.id, job_type="draft_generate", input_data={})
        orphan.status = "running"
        orphan.started_at = datetime.now(timezone.utc) - timedelta(minutes=30)
        orphan.lease_owner = "pid:999999"
        orphan.lease_until = datetime.now(timezone.utc) - timedelta(minutes=10)
        session.add(orphan)
        session.commit()
        result = job_service.reap_stale_jobs(session)
        session.refresh(orphan)
        assert result["reaped"] == 1, result
        assert orphan.status == "failed" and orphan.error_code == "JOB_HEARTBEAT_TIMEOUT"
        events = job_service.list_events(session, orphan.id)
        assert events and json.loads(events[-1].data_json)["code"] == "JOB_HEARTBEAT_TIMEOUT"

        # 3) 排队超时任务被回收
        queued = job_service.create_job(session, project_id=pid, chapter_id=chapter.id, job_type="batch_recap", input_data={})
        queued.created_at = datetime.now(timezone.utc) - timedelta(minutes=20)
        session.add(queued)
        session.commit()
        result = job_service.reap_stale_jobs(session)
        session.refresh(queued)
        assert queued.status == "failed" and queued.error_code == "JOB_QUEUE_TIMEOUT"

        # 4) 蓝图生成中孤儿状态随任务回收恢复
        chapter2 = _ok(client.post(f"/api/chapters/project/{pid}", json={"chapter_no": 20, "title": "孤儿蓝图"}), 201)
        with Session(engine) as s2:
            ch = s2.get(Chapter, chapter2["id"])
            ch.blueprint_status = "generating"
            ch.status = "blueprint_generating"
            ch.blueprint_json = json.dumps({"summary": "旧稿"})
            s2.add(ch)
            bp_job = job_service.create_job(s2, project_id=pid, chapter_id=ch.id, job_type=job_service.BLUEPRINT_GENERATE_JOB_TYPE, input_data={"previous_blueprint_status": "draft", "previous_chapter_status": "planned"})
            bp_job.status = "running"
            bp_job.started_at = datetime.now(timezone.utc) - timedelta(minutes=20)
            bp_job.lease_until = datetime.now(timezone.utc) - timedelta(minutes=20)
            bp_job.lease_owner = "pid:999999"
            s2.add(bp_job)
            s2.commit()
            result = job_service.reap_stale_jobs(s2)
            s2.refresh(bp_job)
            s2.refresh(ch)
            assert bp_job.status == "failed" and bp_job.error_code == "JOB_HEARTBEAT_TIMEOUT"
            assert ch.blueprint_status == "draft" and ch.status == "planned", (ch.blueprint_status, ch.status)

        # 5) 手动兜底入口
        resp = _ok(client.post("/api/jobs/reap-stale"))
        assert "reaped" in resp


def test_release_check():
    temp = Path(tempfile.mkdtemp(prefix="doubao_release_check_"))
    target = temp / "DoubaoWriting"
    (target / "frontend").mkdir(parents=True)
    (target / "DoubaoWriting.exe").write_bytes(b"fake-exe")
    (target / "frontend" / "index.html").write_text("<html>ok</html>", encoding="utf-8")
    backup_root = temp / "backups"
    manifest_root = temp / "releases"

    # dry-run 默认不改动任何文件
    assert release_check.main(["--target", str(target), "--backup-root", str(backup_root), "--manifest-root", str(manifest_root), "--allow-missing-exe"]) == 0
    assert not backup_root.exists() and not manifest_root.exists()

    # apply：备份旧产物 + 写 SHA256 清单
    assert release_check.main(["--target", str(target), "--apply", "--backup-root", str(backup_root), "--manifest-root", str(manifest_root), "--allow-missing-exe"]) == 0
    backups = list(backup_root.glob("DoubaoWriting_*.zip"))
    manifests = list(manifest_root.glob("DoubaoWriting_*.sha256.json"))
    assert len(backups) == 1 and backups[0].stat().st_size > 0
    assert len(manifests) == 1
    manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
    assert manifest["file_count"] == 2 and all(len(item["sha256"]) == 64 for item in manifest["files"])
    assert (manifest_root / manifests[0].name.replace(".json", ".txt")).exists()

    # 清单校验通过；篡改后失败
    assert release_check.main(["--target", str(target), "--verify-manifest", str(manifests[0])]) == 0
    (target / "frontend" / "index.html").write_text("<html>tampered</html>", encoding="utf-8")
    assert release_check.main(["--target", str(target), "--verify-manifest", str(manifests[0])]) == 1

    # 发布目录含敏感 .env 时阻断
    (target / ".env").write_text("OPENAI_API_KEY=secret", encoding="utf-8")
    assert release_check.main(["--target", str(target), "--backup-root", str(backup_root), "--manifest-root", str(manifest_root), "--allow-missing-exe"]) == 1
    (target / ".env").unlink()
    # .env.local 等变体也阻断；.env.example 允许随包分发
    (target / ".env.local").write_text("OPENAI_API_KEY=secret", encoding="utf-8")
    assert release_check.main(["--target", str(target), "--backup-root", str(backup_root), "--manifest-root", str(manifest_root), "--allow-missing-exe"]) == 1
    (target / ".env.local").unlink()
    (target / ".env.example").write_text("OPENAI_API_KEY=", encoding="utf-8")
    assert release_check.main(["--target", str(target), "--backup-root", str(backup_root), "--manifest-root", str(manifest_root), "--allow-missing-exe"]) == 0
    # 畸形清单不应抛异常，而是返回校验失败
    bad_manifest = manifest_root / "bad.sha256.json"
    bad_manifest.write_text(json.dumps({"target": str(target), "files": [{"path": "a"}]}), encoding="utf-8")
    assert release_check.main(["--target", str(target), "--verify-manifest", str(bad_manifest)]) == 1


def main():
    test_prompts()
    print("PROMPT_REGISTRY_OK")
    test_generation_settings()
    print("GENERATION_SETTINGS_OK")
    pid, chapters = test_structure_rhythm_and_precheck()
    print("RHYTHM_PRECHECK_OK")
    test_ledger_gc(pid, chapters)
    print("LEDGER_GC_OK")
    test_job_watchdog()
    print("JOB_WATCHDOG_OK")
    test_release_check()
    print("RELEASE_CHECK_OK")
    print("OPTIMIZATIONS_BACKEND_OK")


if __name__ == "__main__":
    main()