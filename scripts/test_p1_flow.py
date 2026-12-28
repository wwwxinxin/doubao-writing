"""P1 验收测试：审稿分层/复核、角色认知边界、模型路由与预算缓存、认知 API。"""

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

_DB = Path(tempfile.gettempdir()) / "doubao_writing_p1_flow_smoke.db"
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

from app import config as app_config  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, ChapterVersion, FactEvent, Project  # noqa: E402
from app.services import (  # noqa: E402
    budget_service,
    draft_service,
    fact_service,
    generation_settings_service,
    knowledge_service,
    precheck_service,
    review_service,
    trace_service,
)
from app.llm.gateway import llm_gateway  # noqa: E402

BLUEPRINT = {
    "chapter_no": 2,
    "title": "旧钟再响",
    "pov": "第三人称",
    "target_word_count": [100, 10000],
    "scenes": [{"scene_no": 1, "location": "钟楼", "goal": "对质"}],
}


def seed(session: Session) -> tuple[Project, Chapter]:
    project = Project(title="P1 测试", genre="悬疑")
    session.add(project)
    session.commit()
    session.refresh(project)
    chapter = Chapter(
        project_id=project.id,
        chapter_no=2,
        title="旧钟再响",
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
        "钟楼里很安静。沈砚看着旧钟，阿荞站在门口。",
        kind="ai_generated",
        label_prefix="AI 正文",
        generator="draft_agent",
        prompt_version="draft_v4",
        model_name="mock-model",
    )
    session.refresh(chapter)
    return project, chapter


def test_knowledge(session: Session, project: Project, chapter: Chapter) -> None:
    # 1) 手工创建 + 上下文卡 + 预检命中
    knowledge_service.create_manual_knowledge(
        session,
        project_id=project.id,
        knower="沈砚",
        state="does_not_know",
        title="铜钥匙藏在钟楼夹层",
        chapter_id=None,
    )
    knowledge_service.create_manual_knowledge(
        session,
        project_id=project.id,
        knower="阿荞",
        state="suspects",
        title="旧钟与失踪案有关",
        chapter_id=None,
    )
    fact_service.clear_context_cache()
    context, stats = knowledge_service.build_knowledge_context(session, project.id, chapter)
    assert "角色认知边界" in context and "沈砚" in context and "不知道" in context, context
    assert stats["included"] is True and stats["characters"] == 2, stats

    violating = "沈砚早就知道铜钥匙藏在钟楼夹层。阿荞确信旧钟与失踪案有关。村里人都散了。门外下着雨。"
    issues, kstats = knowledge_service.run_knowledge_prechecks(
        session, project, chapter, violating, BLUEPRINT
    )
    assert kstats["violations"] >= 1, kstats
    assert any(i["code"] == "knowledge_boundary_violation" for i in issues), issues
    # 否定句不误报
    safe = "沈砚不知道铜钥匙藏在钟楼夹层，他只看见地上的灰。"
    safe_issues, _ = knowledge_service.run_knowledge_prechecks(
        session, project, chapter, safe, BLUEPRINT
    )
    assert not safe_issues, safe_issues

    # 2) 面板与 proposed 状态
    proposed = FactEvent(
        project_id=project.id,
        chapter_id=chapter.id,
        event_type="knowledge",
        entity_type="character",
        entity_name="周砚",
        content="周砚不知道账本在谁手里",
        payload_json=json.dumps(
            {"knowledge_key": "账本", "knowledge_title": "账本在谁手里", "knowledge_state": "does_not_know"},
            ensure_ascii=False,
        ),
        source="ai",
        status="proposed",
        confidence=0.8,
    )
    session.add(proposed)
    session.commit()
    panel = knowledge_service.build_knowledge_panel(session, project.id)
    assert panel["stats"]["confirmed_count"] >= 2 and panel["stats"]["proposed_count"] == 1, panel["stats"]
    assert any(c["name"] == "沈砚" for c in panel["characters"])
    # proposed 不注入上下文
    ctx_prop, _ = knowledge_service.build_knowledge_context(session, project.id, chapter)
    assert "账本在谁手里" not in ctx_prop


def test_precheck_layers(session: Session, project: Project, chapter: Chapter) -> None:
    dup_para = "雨打在旧钟上，发出沉闷的声响，像有人在暗处敲着一段没有尽头的节拍，久久没有散去，仿佛整座钟楼都跟着轻轻震动起来。"
    draft = (
        "我走进钟楼。我站在窗边。我谁都没有看见。我抬头看钟。我听见雨声。我握紧钥匙。我转过身。我推开木门。\n\n"
        + dup_para
        + "\n\n"
        + dup_para
        + "\n\n“门没锁。\n\n风从走廊尽头灌进来，把桌上的纸吹得满地都是，谁也没有去捡。"
    )
    result = precheck_service.run_prechecks(
        session, project, chapter, draft, BLUEPRINT
    )
    issues = result["issues"]
    stats = result["stats"]
    codes = {i.get("code") for i in issues}
    assert "duplicate_paragraph" in codes, issues
    assert "quote_unbalanced" in codes, issues
    assert "pov_drift" in codes, issues
    assert stats["structural"]["duplicate_paragraphs"] >= 1, stats
    assert stats["pov"]["drift"] is True, stats

    # 引号成对、无重复时不误报
    clean = "“门没锁。”他说。她点点头，把伞收起来。雨声渐渐小了。"
    clean_result = precheck_service.run_prechecks(
        session, project, chapter, clean, {"chapter_no": 2, "title": "旧钟再响", "pov": "第三人称"}
    )
    clean_codes = {i.get("code") for i in clean_result["issues"]}
    assert "duplicate_paragraph" not in clean_codes and "quote_unbalanced" not in clean_codes
    assert clean_result["stats"]["pov"]["drift"] is False


def test_issue_closure() -> None:
    previous = [
        {"severity": "major", "category": "continuity", "description": "阿莘失踪年数写成三年前", "evidence": "三年前", "suggestion": "改成十二年前"},
        {"severity": "major", "category": "prose", "description": "对白缺少动作描写", "evidence": "连续对白", "suggestion": "补动作"},
    ]
    current = [
        {"severity": "major", "category": "prose", "description": "对白缺少动作描写", "evidence": "连续对白", "suggestion": "补动作"},
        {"severity": "major", "category": "character", "description": "角色视线越界", "evidence": "沈砚知道", "suggestion": "改不知道"},
    ]
    checks = [
        {"fingerprint": review_service.issue_fingerprint(previous[0]), "status": "resolved", "note": "已改成十二年前"},
        {"fingerprint": review_service.issue_fingerprint(previous[1]), "status": "persists", "note": "仍在"},
    ]
    closure = review_service.build_issue_closure(previous, current, checks)
    assert closure["previous_count"] == 2, closure
    assert closure["resolved_count"] == 1, closure
    assert closure["persists_count"] == 1, closure
    assert closure["new_blocking_count"] == 1, closure
    statuses = {item["status"] for item in closure["items"]}
    assert "resolved" in statuses and "persists" in statuses, closure


def test_routing_budget_cache(session: Session, project: Project, chapter: Chapter) -> None:
    old = (
        app_config.settings.fast_model,
        app_config.settings.strong_model,
        app_config.settings.escalation_model,
    )
    try:
        app_config.settings.fast_model = "fast-x"
        app_config.settings.strong_model = "strong-y"
        app_config.settings.escalation_model = "up-z"
        assert llm_gateway.resolve_model_name("draft") == "fast-x"
        assert llm_gateway.resolve_model_name("fix") == "fast-x"
        assert llm_gateway.resolve_model_name("review") == "strong-y"
        assert llm_gateway.resolve_model_name("blueprint") == "strong-y"
        assert llm_gateway.resolve_model_name("review", escalate=True) == "up-z"
    finally:
        (
            app_config.settings.fast_model,
            app_config.settings.strong_model,
            app_config.settings.escalation_model,
        ) = old

    # trace 记录 model_name 并参与预算统计
    trace_service.record_model_trace(
        project_id=project.id,
        chapter_id=chapter.id,
        agent_name="review_agent",
        prompt_version="review_v5",
        model_name="strong-y",
        messages=[{"role": "user", "content": "测试"}],
        usage={"prompt_tokens": 600, "completion_tokens": 400},
        status="success",
    )
    totals = budget_service.get_usage_totals(session, chapter.project_id)
    assert totals["project_tokens"] >= 1000, totals
    usage = budget_service.check_budget(session, chapter.project_id, chapter.id)
    assert usage["chapter_used"] >= 1000, usage

    # 预算拒绝
    with Session(engine) as s:
        config = generation_settings_service.get_stored_config()
        config["chapter_token_budget"] = 500
        generation_settings_service.save_config(s, config)
    try:
        try:
            budget_service.ensure_budget(session, chapter.project_id, chapter.id)
            raise AssertionError("应触发预算拒绝")
        except budget_service.BudgetExceededError:
            pass
    finally:
        with Session(engine) as s:
            config = generation_settings_service.get_stored_config()
            config["chapter_token_budget"] = 0
            generation_settings_service.save_config(s, config)

    # 上下文缓存命中与设置变更失效
    with Session(engine) as s:
        config = generation_settings_service.get_stored_config()
        config["context_cache_ttl_seconds"] = 60
        generation_settings_service.save_config(s, config)
    fact_service.clear_context_cache()
    os.environ["OPENAI_API_KEY"] = ""
    first = asyncio.run(fact_service.build_continuity_bundle_async(session, project.id, chapter))
    second = asyncio.run(fact_service.build_continuity_bundle_async(session, project.id, chapter))
    assert first["stats"]["context_cache_hit"] is False, first["stats"]
    assert second["stats"]["context_cache_hit"] is True, second["stats"]
    with Session(engine) as s:
        config = generation_settings_service.get_stored_config()
        config["precheck_title_max_chars"] = 42
        generation_settings_service.save_config(s, config)
    third = asyncio.run(fact_service.build_continuity_bundle_async(session, project.id, chapter))
    assert third["stats"]["context_cache_hit"] is False, third["stats"]


def test_api(client: TestClient, session: Session, project: Project) -> None:
    get_res = client.get(f"/api/projects/{project.id}/knowledge")
    assert get_res.status_code == 200, get_res.text
    payload = get_res.json()
    assert payload["stats"]["confirmed_count"] >= 2, payload["stats"]
    created = client.post(
        f"/api/projects/{project.id}/knowledge",
        json={
            "knower": "阿荞",
            "state": "mistaken",
            "title": "沈砚已经把钥匙拿走",
            "knowledge_key": "key_holder",
        },
    )
    assert created.status_code == 201, created.text
    data = created.json()
    assert any(
        char["name"] == "阿荞" and any(e["state"] == "mistaken" for e in char["entries"])
        for char in data["characters"]
    ), data["characters"]
    bad = client.post(
        f"/api/projects/{project.id}/knowledge",
        json={"knower": "", "state": "knows", "title": "x"},
    )
    assert bad.status_code in {400, 422}, bad.text
    panel = client.get(f"/api/projects/{project.id}/knowledge").json()
    assert panel["stats"]["proposed_count"] == 1, panel["stats"]
    proposed = panel["proposed"][0]
    confirmed = client.post(f"/api/facts/{proposed['fact_id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    after = client.get(f"/api/projects/{project.id}/knowledge").json()
    assert after["stats"]["proposed_count"] == 0, after["stats"]

    # 写作参数新增预算/缓存/短路段字段可保存并回显
    gs = client.get("/api/generation-settings").json()
    config = gs["config"]
    assert "project_token_budget" in config and "chapter_token_budget" in config
    assert "context_cache_ttl_seconds" in config and "precheck_short_circuit" in config
    config["project_token_budget"] = 123000
    config["chapter_token_budget"] = 4500
    config["context_cache_ttl_seconds"] = 30
    config["precheck_short_circuit"] = False
    saved = client.put("/api/generation-settings", json={"config": config})
    assert saved.status_code == 200, saved.text
    effective = saved.json().get("effective") or {}
    assert effective.get("project_token_budget") == 123000, effective
    assert effective.get("chapter_token_budget") == 4500, effective
    assert effective.get("context_cache_ttl_seconds") == 30, effective
    assert effective.get("precheck_short_circuit") is False, effective

    # 模型状态返回三类路由模型字段
    status = client.get("/api/model/status").json()
    assert "fast_model" in status and "strong_model" in status and "escalation_model" in status

    # 前端包含认知面板、模型路由、预算缓存与复核事件入口
    html = client.get("/").text
    for marker in (
        'id="projectKnowledgeBtn"',
        'id="projectKnowledgeModal"',
        'id="modelFastInput"',
        'id="gsProjectTokenBudget"',
        'id="gsContextCacheTtl"',
        'id="gsPrecheckShortCircuit"',
    ):
        assert marker in html, marker


def main() -> None:
    with TestClient(app) as client:
        with Session(engine) as session:
            project, chapter = seed(session)
            test_knowledge(session, project, chapter)
            test_precheck_layers(session, project, chapter)
            test_issue_closure()
            test_routing_budget_cache(session, project, chapter)
            test_api(client, session, project)
    print("P1_FLOW_OK")


if __name__ == "__main__":
    main()