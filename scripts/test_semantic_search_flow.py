"""AI 语义检索冒烟测试：临时 SQLite + 模拟模型（不访问真实模型）。

覆盖：
1. 关键词检索兼容；
2. AI 查询理解 + 候选重排 + 扩展词召回；
3. 本地零命中时由扩展词重新召回；
4. 未配置模型 / 模型异常 / 解析失败自动回退本地检索；
5. 调用记录（ModelTrace）、参数校验与版本范围；
6. 语义结果缓存命中、范围隔离、正文变化失效与 TTL 过期。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_semantic_search_smoke.db"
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

from app.database import engine  # noqa: E402
from app.llm.gateway import ModelNotConfiguredError, llm_gateway  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, ChapterVersion, ModelTrace, Project  # noqa: E402
from app.services import search_service  # noqa: E402

SQLModel.metadata.create_all(engine)
client = TestClient(app)
search_service.clear_semantic_search_cache()

CALLS: list[dict] = []
SCENARIO: dict = {}


def _prompt(messages) -> str:
    return "\n".join(str(item.get("content") or "") for item in messages)


def _candidate_map(prompt: str) -> dict[str, str]:
    pairs = re.findall(r"\[(c\d+)\] 第 \d+ 章《(.+?)》", prompt)
    return {title: cid for cid, title in pairs}


async def fake_chat(messages, **kwargs):
    prompt = _prompt(messages)
    CALLS.append({"messages": messages, "prompt": prompt, "kwargs": kwargs})
    assert "长篇小说全文检索助手" in prompt
    assert kwargs.get("json_mode") is True
    assert kwargs.get("temperature") == 0.1

    if SCENARIO["mode"] == "error":
        raise RuntimeError("mock upstream 502")
    if SCENARIO["mode"] == "parse_error":
        return "我觉得是潮汐钟，不是 JSON。", {"prompt_tokens": 50, "completion_tokens": 12}
    if SCENARIO["mode"] == "rank":
        blocks = re.findall(r"\[(c\d+)\] 第 \d+ 章《(.+?)》\n([^\n]*)", prompt)
        candidates = {title: cid for cid, title, _ in blocks}
        ranking = []
        if SCENARIO.get("rank_snippet_contains"):
            marker = SCENARIO["rank_snippet_contains"]
            for cid, _, snippet in blocks:
                if marker in snippet:
                    ranking.append(
                        {
                            "id": cid,
                            "score": 96,
                            "reason": f"片段包含“{marker}”，与查询意图直接相关",
                        }
                    )
                    break
        else:
            for index, title in enumerate(SCENARIO.get("rank_titles", [])):
                if title in candidates:
                    ranking.append(
                        {
                            "id": candidates[title],
                            "score": 95 - index * 20,
                            "reason": f"“{title}”与查询意图直接相关",
                        }
                    )
        # 模型故意给出无效 id 和低分项，验证服务过滤
        ranking.append({"id": "c99", "score": 99, "reason": "不存在的候选"})
        ranking.append({"id": "", "score": 10, "reason": "低分"})
        payload = {
            "interpretation": "想找与潮汐钟声有关的情节",
            "keywords": SCENARIO["keywords"],
            "ranking": ranking,
        }
        return json.dumps(payload, ensure_ascii=False), {
            "prompt_tokens": 700,
            "completion_tokens": 120,
            "total_tokens": 820,
        }
    if SCENARIO["mode"] == "expand_only":
        assert "本地关键词检索没有召回候选片段" in prompt
        payload = {
            "interpretation": "想找老师或班主任失踪的情节",
            "keywords": SCENARIO["keywords"],
            "ranking": [],
        }
        return json.dumps(payload, ensure_ascii=False), {
            "prompt_tokens": 300,
            "completion_tokens": 80,
            "total_tokens": 380,
        }
    raise AssertionError("未知模拟场景")


def _add_chapter(pid: str, no: int, title: str, content: str) -> str:
    with Session(engine) as session:
        chapter = Chapter(project_id=pid, chapter_no=no, title=title, status="draft_ready")
        session.add(chapter)
        session.commit()
        session.refresh(chapter)
        version = ChapterVersion(
            chapter_id=chapter.id,
            version_no=1,
            kind="manual_save",
            label="初稿 v1",
            content_md=content,
            content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            source="manual",
        )
        session.add(version)
        session.commit()
        session.refresh(version)
        chapter.current_version_id = version.id
        chapter.word_count = len(re.sub(r"\s+", "", content))
        session.add(chapter)
        session.commit()
        return chapter.id


def _traces(pid: str) -> list[ModelTrace]:
    with Session(engine) as session:
        return list(
            session.exec(
                select(ModelTrace)
                .where(
                    ModelTrace.project_id == pid,
                    ModelTrace.agent_name == "semantic_search_agent",
                )
                .order_by(ModelTrace.created_at.asc())
            ).all()
        )


def main() -> None:
    project = client.post(
        "/api/projects",
        json={
            "title": "雾港钟楼（语义检索测试）",
            "genre": "悬疑",
            "sub_genre": "年代",
            "logline": "守夜人追查潮汐钟与旧钟楼的秘密。",
        },
    )
    assert project.status_code in (200, 201), project.text
    pid = project.json()["id"]

    ch1_id = _add_chapter(
        pid,
        1,
        "潮声",
        "周砚在灯塔值夜时发现潮汐钟停在十九点，钟面结了一层盐霜。",
    )
    ch2_id = _add_chapter(
        pid,
        2,
        "钟楼旧事",
        "钟楼的管理员说，守夜人曾在暴雨夜听见铜钟自己响了三下，那口钟早已搬走。",
    )
    ch3_id = _add_chapter(
        pid,
        3,
        "潮汐钟下",
        "潮汐钟再次响起，周砚把耳朵贴在冰凉的钟壁上，听见里面像有海水在退潮。",
    )
    ch4_id = _add_chapter(
        pid,
        4,
        "旧校舍",
        "班主任在旧校舍不见了，桌上只留下半截粉笔和一张写着别回头的字条。",
    )

    # 1. 关键词检索保持兼容
    keyword_resp = client.get(
        f"/api/projects/{pid}/search",
        params={"q": "潮汐钟", "scope": "current", "limit": 30},
    )
    assert keyword_resp.status_code == 200, keyword_resp.text
    keyword_data = keyword_resp.json()
    assert keyword_data["mode"] == "keyword"
    assert keyword_data["total"] >= 2
    assert "semantic" not in keyword_data
    keyword_titles = [item["chapter_title"] for item in keyword_data["items"]]
    assert "潮声" in keyword_titles and "潮汐钟下" in keyword_titles
    assert keyword_data["items"][0]["chapter_title"] == "潮汐钟下"  # 标题命中优先

    # 2. AI 重排 + 扩展词召回：AI 把本地第二候选排到第一，并补回本地未命中的“钟楼旧事”
    SCENARIO.clear()
    SCENARIO.update(
        {
            "mode": "rank",
            "rank_titles": ["潮声", "潮汐钟下"],
            "keywords": ["钟楼", "守夜人"],
        }
    )
    with patch.object(llm_gateway, "chat", fake_chat):
        semantic_resp = client.get(
            f"/api/projects/{pid}/search",
            params={"q": "潮汐钟", "scope": "current", "limit": 30, "mode": "semantic"},
        )
    assert semantic_resp.status_code == 200, semantic_resp.text
    semantic_data = semantic_resp.json()
    assert semantic_data["mode"] == "semantic"
    meta = semantic_data["semantic"]
    assert meta["applied"] is True and meta["fallback"] is False
    assert meta["interpretation"] == "想找与潮汐钟声有关的情节"
    assert meta["keywords"] == ["钟楼", "守夜人"]
    assert meta["candidate_count"] == 2
    assert meta["ranked_count"] == 2
    assert meta["expanded_count"] == 1
    assert meta["local_total"] == 2
    assert meta["model"] == "mock-model"
    assert meta["notice"] == ""
    items = semantic_data["items"]
    assert [item["chapter_title"] for item in items] == ["潮声", "潮汐钟下", "钟楼旧事"]
    assert items[0]["semantic_matched"] == "ranked"
    assert items[0]["semantic_score"] == 95
    assert "直接相关" in items[0]["semantic_reason"]
    assert items[1]["semantic_score"] == 75
    assert items[2]["semantic_matched"] == "expanded"
    assert items[2]["chapter_id"] == ch2_id
    assert set(items[2]["semantic_keywords"]) >= {"钟楼", "守夜人"}
    assert items[2]["snippet"]
    assert items[0]["chapter_id"] == ch1_id and items[1]["chapter_id"] == ch3_id

    call = CALLS[-1]
    assert "雾港钟楼（语义检索测试）" in call["prompt"]
    assert "作者搜索词：潮汐钟" in call["prompt"]
    assert "搜索范围：各章当前版本" in call["prompt"]
    assert "周砚在灯塔值夜时发现潮汐钟停在十九点" in call["prompt"]

    # 3. 本地零命中：由 AI 扩展词重新召回
    SCENARIO.clear()
    SCENARIO.update({"mode": "expand_only", "keywords": ["班主任", "不见了"]})
    with patch.object(llm_gateway, "chat", fake_chat):
        expand_resp = client.get(
            f"/api/projects/{pid}/search",
            params={"q": "老师失踪了", "scope": "current", "mode": "semantic"},
        )
    assert expand_resp.status_code == 200, expand_resp.text
    expand_data = expand_resp.json()
    assert expand_data["mode"] == "semantic"
    assert expand_data["semantic"]["applied"] is True
    assert expand_data["semantic"]["candidate_count"] == 0
    assert expand_data["semantic"]["ranked_count"] == 0
    assert expand_data["semantic"]["expanded_count"] == 1
    assert expand_data["semantic"]["local_total"] == 0
    assert [item["chapter_title"] for item in expand_data["items"]] == ["旧校舍"]
    assert expand_data["items"][0]["chapter_id"] == ch4_id
    assert expand_data["items"][0]["semantic_matched"] == "expanded"

    # 4. 版本范围参数会传入模型，并返回历史版本结果
    with Session(engine) as session:
        chapter = session.get(Chapter, ch1_id)
        assert chapter is not None
        old_version = ChapterVersion(
            chapter_id=ch1_id,
            version_no=2,
            kind="ai_fixed",
            label="历史版本 v2",
            content_md="旧版片段：潮汐钟内部刻着一串陌生编号，钟楼深处传来回声。",
            content_hash=hashlib.sha256("旧版片段".encode("utf-8")).hexdigest(),
            source="ai_fix",
        )
        session.add(old_version)
        session.commit()
        session.refresh(old_version)
        old_version_id = old_version.id
        chapter.current_version_id = old_version_id
        session.add(chapter)
        session.commit()

    SCENARIO.clear()
    SCENARIO.update(
        {
            "mode": "rank",
            "rank_titles": ["潮声"],
            "rank_snippet_contains": "旧版片段",
            "keywords": ["钟楼"],
        }
    )
    with patch.object(llm_gateway, "chat", fake_chat):
        versions_resp = client.get(
            f"/api/projects/{pid}/search",
            params={"q": "潮汐钟", "scope": "versions", "mode": "semantic", "limit": 30},
        )
    assert versions_resp.status_code == 200, versions_resp.text
    versions_data = versions_resp.json()
    assert "搜索范围：全部历史版本" in CALLS[-1]["prompt"]
    version_ids = {item["version_id"] for item in versions_data["items"]}
    assert versions_data["items"][0]["version_id"] == old_version_id
    assert versions_data["items"][0]["version_kind"] == "ai_fixed"
    assert any(item["version_kind"] == "manual_save" for item in versions_data["items"])
    assert len(version_ids) == len(versions_data["items"])

    # 5. 未配置模型：直接回退本地关键词检索
    traces_before = len(_traces(pid))
    with patch.object(llm_gateway, "api_key", ""):
        no_model_resp = client.get(
            f"/api/projects/{pid}/search",
            params={"q": "潮汐钟", "scope": "current", "mode": "semantic"},
        )
    assert no_model_resp.status_code == 200, no_model_resp.text
    no_model = no_model_resp.json()
    assert no_model["mode"] == "semantic"
    assert no_model["semantic"]["applied"] is False
    assert no_model["semantic"]["fallback"] is True
    assert "尚未配置模型" in no_model["semantic"]["notice"]
    assert no_model["total"] == keyword_data["total"]
    assert len(no_model["items"]) == len(keyword_data["items"])
    assert all("semantic_matched" not in item for item in no_model["items"])
    assert len(_traces(pid)) == traces_before

    # 6. 模型异常：回退并记录失败 Trace
    SCENARIO.clear()
    SCENARIO.update({"mode": "error"})
    with patch.object(llm_gateway, "chat", fake_chat):
        error_resp = client.get(
            f"/api/projects/{pid}/search",
            params={"q": "潮汐钟", "scope": "current", "mode": "semantic"},
        )
    assert error_resp.status_code == 200, error_resp.text
    error_data = error_resp.json()
    assert error_data["semantic"]["applied"] is False
    assert error_data["semantic"]["fallback"] is True
    assert "AI 语义分析失败" in error_data["semantic"]["notice"]
    assert "mock upstream 502" in error_data["semantic"]["notice"]
    assert error_data["total"] == keyword_data["total"]

    # 7. 解析失败：回退并记录解析失败 Trace
    SCENARIO.clear()
    SCENARIO.update({"mode": "parse_error"})
    with patch.object(llm_gateway, "chat", fake_chat):
        parse_resp = client.get(
            f"/api/projects/{pid}/search",
            params={"q": "潮汐钟", "scope": "current", "mode": "semantic"},
        )
    assert parse_resp.status_code == 200, parse_resp.text
    parse_data = parse_resp.json()
    assert parse_data["semantic"]["applied"] is False
    assert parse_data["semantic"]["fallback"] is True
    assert "无法解析" in parse_data["semantic"]["notice"]
    assert parse_data["total"] == keyword_data["total"]

    traces = _traces(pid)
    assert len(traces) == 5, [trace.status for trace in traces]
    statuses = [trace.status for trace in traces]
    assert statuses.count("success") == 3
    assert statuses.count("failed") == 1
    assert statuses.count("parse_error") == 1
    success_traces = [trace for trace in traces if trace.status == "success"]
    assert success_traces[0].prompt_version == "semantic_search_v1"
    assert success_traces[0].input_tokens == 700
    assert success_traces[0].output_tokens == 120
    assert success_traces[0].latency_ms is not None
    assert "想找与潮汐钟声有关的情节" in (success_traces[0].response_json or "")
    failed = [trace for trace in traces if trace.status == "failed"][0]
    assert "mock upstream 502" in (failed.error_message or "")
    parse_failed = [trace for trace in traces if trace.status == "parse_error"][0]
    assert "不是 JSON" in (parse_failed.response_json or "")

    # 8. 参数与错误分支
    assert (
        client.get(
            f"/api/projects/{pid}/search",
            params={"q": "潮汐钟", "mode": "unknown"},
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/projects/no-such/search",
            params={"q": "潮汐钟", "mode": "semantic"},
        ).status_code
        == 404
    )
    assert client.get(f"/api/projects/{pid}/search", params={"q": ""}).status_code == 422

    with Session(engine) as session:
        assert session.get(Project, pid) is not None
        assert session.exec(select(ModelTrace).where(ModelTrace.project_id == pid)).all()

    assert len(CALLS) == 5  # 重排、零命中扩展、版本范围、异常、解析失败

    # 9. 结果缓存：相同查询、范围、正文与模型配置复用结果，不重复调用模型
    search_service.clear_semantic_search_cache()
    SCENARIO.clear()
    SCENARIO.update(
        {
            "mode": "rank",
            "rank_titles": ["潮声", "潮汐钟下"],
            "keywords": ["钟楼", "守夜人"],
        }
    )
    calls_before = len(CALLS)
    traces_before = len(_traces(pid))
    cache_params = {"q": "潮汐钟", "scope": "current", "mode": "semantic", "limit": 30}
    with patch.object(llm_gateway, "chat", fake_chat):
        first_resp = client.get(f"/api/projects/{pid}/search", params=cache_params)
        second_resp = client.get(f"/api/projects/{pid}/search", params=cache_params)
    assert first_resp.status_code == 200 and second_resp.status_code == 200
    first_data = first_resp.json()
    second_data = second_resp.json()
    assert first_data["semantic"]["cached"] is False
    assert second_data["semantic"]["cached"] is True
    assert second_data["items"] == first_data["items"]
    assert second_data["semantic"]["ranked_count"] == first_data["semantic"]["ranked_count"]
    assert len(CALLS) == calls_before + 1
    assert len(_traces(pid)) == traces_before + 1

    # 相同查询不同范围不共用缓存
    with patch.object(llm_gateway, "chat", fake_chat):
        versions_resp = client.get(
            f"/api/projects/{pid}/search",
            params={"q": "潮汐钟", "scope": "versions", "mode": "semantic", "limit": 30},
        )
    assert versions_resp.status_code == 200, versions_resp.text
    assert versions_resp.json()["semantic"]["cached"] is False
    assert len(CALLS) == calls_before + 2

    # 正文变化（新增版本并设为当前版本）后缓存自动失效
    with Session(engine) as session:
        chapter = session.get(Chapter, ch4_id)
        assert chapter is not None
        changed_content = "新版片段：班主任在旧校舍留下潮湿脚印，墙上还写着潮汐钟的刻度。"
        new_version = ChapterVersion(
            chapter_id=ch4_id,
            version_no=2,
            kind="manual_save",
            label="修改稿 v2",
            content_md=changed_content,
            content_hash=hashlib.sha256(changed_content.encode("utf-8")).hexdigest(),
            source="manual",
        )
        session.add(new_version)
        session.commit()
        session.refresh(new_version)
        chapter.current_version_id = new_version.id
        session.add(chapter)
        session.commit()
    with patch.object(llm_gateway, "chat", fake_chat):
        changed_resp = client.get(f"/api/projects/{pid}/search", params=cache_params)
    assert changed_resp.status_code == 200, changed_resp.text
    assert changed_resp.json()["semantic"]["cached"] is False
    assert len(CALLS) == calls_before + 3

    # 缓存 TTL 过期后重新调用模型
    for key, (_, payload) in list(search_service._SEMANTIC_CACHE.items()):
        search_service._SEMANTIC_CACHE[key] = (time.monotonic() - 1, payload)
    with patch.object(llm_gateway, "chat", fake_chat):
        expired_resp = client.get(f"/api/projects/{pid}/search", params=cache_params)
    assert expired_resp.status_code == 200, expired_resp.text
    assert expired_resp.json()["semantic"]["cached"] is False
    assert len(CALLS) == calls_before + 4

    print("SEMANTIC_SEARCH_FLOW_OK")


if __name__ == "__main__":
    main()