"""素材库 / 正文润色 / 投稿资料与 AI 投稿大纲冒烟测试：临时 SQLite + 模拟模型。"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_materials_submission_smoke.db"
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
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Chapter,
    ChapterVersion,
    CharacterStateEvent,
    InspirationProfile,
    ModelTrace,
    Outline,
    Project,
    SettingEntry,
    Volume,
    VolumeGoal,
)
from app.services import fact_service, inspiration_service, materials_service  # noqa: E402
from app.services.export_service import build_full_export  # noqa: E402
from app.services.import_service import import_full_export  # noqa: E402

CALLS: list[list[dict]] = []


def _prompt(messages) -> str:
    return "\n".join(str(item.get("content") or "") for item in messages)


async def fake_chat(messages, **kwargs):
    prompt = _prompt(messages)
    CALLS.append(messages)
    if "长篇小说正文润色引擎" in prompt:
        assert kwargs.get("json_mode") not in (True, False)
        if "本次不修改" in prompt:
            # 返回与原文一致的内容，验证不产生重复版本
            marker = "待润色正文：\n"
            return (
                prompt.split(marker, 1)[1].split("\n\n请输出完整的润色后正文", 1)[0],
                {"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200},
            )
        return (
            "润色后：" + prompt.split("待润色正文：\n", 1)[1].split("\n\n请输出完整的润色后正文", 1)[0],
            {"prompt_tokens": 120, "completion_tokens": 130, "total_tokens": 250},
        )
    if "长篇小说编辑与投稿顾问" in prompt:
        assert kwargs.get("json_mode") not in (True, False)
        assert "《素材投稿测试》" in prompt
        assert "灯塔" in prompt
        assert "突出悬疑" in prompt
        outline = """# 《素材投稿测试》投稿大纲

## 一、作品名片
- 书名：《素材投稿测试》
- 题材标签：悬疑
- 篇幅/状态：目标 30 万字，连载中
- 一句话简介：灯塔守夜人追查潮汐异常与十年旧案。

## 二、作品简介
灯塔守夜人周砚在停船倒计时前发现潮汐异常，顺着旧灯塔留下的线索追查十年前失踪旧案。随着旧港主介入，他必须在封港前找出真相，否则整座港城将再次被潮汐吞没。

## 三、核心卖点
- 灯塔与潮汐倒计时带来强悬念。
- 守夜人查旧案，小人物对抗旧港势力。

## 四、世界观设定
### 世界背景
港城靠潮汐航运而生，灯塔守夜人负责记录异常潮汐。
### 金手指 / 核心设定
（待作者补充）
### 背景事件
十年前旧灯塔事故留下未解旧案。

## 五、主角档案
（待作者补充）

## 六、主要人物与关系
（待作者补充）

## 七、分卷剧情大纲
- 第一卷《潮汐之门》：查明灯塔潮汐异常背后的旧案。

## 八、开篇钩子与节奏规划
用停船倒计时和异常潮汐抓人。

## 九、后续走向与结局方向
（待作者补充）

## 十、作者核对提示
- 金手指设定待作者补充。
- 主角档案待作者补充。
"""
        return outline, {"prompt_tokens": 300, "completion_tokens": 420, "total_tokens": 720}
    raise AssertionError("未识别的模拟模型请求：" + prompt[:120])


async def failing_chat(messages, **kwargs):
    raise RuntimeError("mock upstream 502")


def _seed_project_data(pid: str) -> tuple[str, str]:
    """写入章节、大纲、设定、卷目标等用于上下文/投稿测试。"""
    with Session(engine) as session:
        chapter = Chapter(
            project_id=pid,
            chapter_no=1,
            title="潮声",
            summary="周砚在灯塔值夜时发现潮汐停摆。",
            status="draft_ready",
        )
        session.add(chapter)
        session.commit()
        session.refresh(chapter)
        content = "夜潮停在礁石外，周砚提着灯走上塔顶，听见旧钟在无人处敲了十三下。"
        version = ChapterVersion(
            chapter_id=chapter.id,
            version_no=1,
            kind="manual_save",
            label="原稿 v1",
            content_md=content,
            content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            source="manual",
        )
        session.add(version)
        session.commit()
        session.refresh(version)
        chapter.current_version_id = version.id
        chapter.word_count = 36
        chapter.blueprint_status = "approved"
        chapter.blueprint_json = json.dumps({"chapter_no": 1, "goal": "发现潮汐停摆"}, ensure_ascii=False)
        session.add(chapter)

        session.add(
            Outline(
                project_id=pid,
                level="L1",
                version_no=1,
                content_md="# 总纲\n灯塔守夜人周砚追查潮汐异常与十年旧案。",
                status="approved",
            )
        )
        session.add(
            Volume(
                project_id=pid,
                title="潮汐之门",
                summary="周砚在封港前查明旧案。",
                order_index=0,
            )
        )
        entry = SettingEntry(
            project_id=pid,
            category="character",
            name="周砚",
            role="灯塔守夜人",
            summary="沉默寡言，熟悉潮汐与旧灯塔。",
            status="active",
        )
        session.add(entry)
        session.add(
            InspirationProfile(
                project_id=pid,
                premise="灯塔守夜人周砚发现潮汐异常，追查一桩十年旧案。",
                protagonist="周砚，灯塔守夜人",
                core_conflict="停船倒计时与旧港主的阻挠",
            )
        )
        session.add(
            VolumeGoal(
                project_id=pid,
                order_index=0,
                title="潮汐之门",
                goal="查明灯塔潮汐异常背后的旧案",
                plot_direction="守夜人遇袭，线索指向港务局",
                progression="前段立谜，中段围城，后段反攻",
                ending_hook="旧港主带着另一半钥匙出现",
                status="confirmed",
            )
        )
        session.commit()
        session.refresh(entry)
        session.add(
            CharacterStateEvent(
                project_id=pid,
                entry_id=entry.id,
                chapter_no=1,
                status="active",
                location="旧灯塔塔顶",
                summary="发现潮汐停摆与旧钟异响。",
            )
        )
        session.commit()
        return chapter.id, content


def main() -> None:
    SQLModel.metadata.create_all(engine)

    with TestClient(app) as client:
        created = client.post(
            "/api/projects",
            json={
                "title": "素材投稿测试",
                "genre": "悬疑",
                "logline": "灯塔守夜人追查潮汐异常与十年旧案。",
                "target_words": 300000,
            },
        )
        assert created.status_code == 201, created.text
        pid = created.json()["id"]
        other = client.post("/api/projects", json={"title": "另一本测试"})
        assert other.status_code == 201, other.text
        other_pid = other.json()["id"]

        # ---------- 素材库 CRUD 与选用规则 ----------
        empty = client.get(f"/api/projects/{pid}/materials")
        assert empty.status_code == 200, empty.text
        library = empty.json()
        assert library["items"] == []
        assert library["stats"]["total_count"] == 0
        assert library["stats"]["active_count"] == 0
        assert len(library["stages"]) == 5
        assert [stage["key"] for stage in library["stages"]] == [
            "inspiration",
            "draft",
            "polish",
            "general",
            "sample",
        ]
        assert client.get("/api/projects/no-such/materials").status_code == 404

        # 校验：风格模板不能放入个人范文环节；空白标题/正文被拒绝
        bad = client.post(
            f"/api/projects/{pid}/materials",
            json={"kind": "template", "stage": "sample", "title": "坏模板", "content": "内容"},
        )
        assert bad.status_code == 400, bad.text
        assert "个人范文" in bad.json()["detail"]
        blank = client.post(
            f"/api/projects/{pid}/materials",
            json={"title": "   ", "content": "内容"},
        )
        assert blank.status_code == 400, blank.text
        blank_content = client.post(
            f"/api/projects/{pid}/materials",
            json={"title": "标题", "content": "   "},
        )
        assert blank_content.status_code == 400, blank_content.text

        # 个人范文：即使传 draft 也归到 sample 环节
        sample = client.post(
            f"/api/projects/{pid}/materials",
            json={
                "kind": "sample",
                "stage": "draft",
                "title": "个人范文·雾港开头",
                "content": "雾从码头漫上来，灯影被潮气揉碎。他没有回头，只把铜钥匙按进掌心。",
                "note": "只参考短句节奏与冷雾氛围。",
                "tags": "冷雾,短句",
            },
        )
        assert sample.status_code == 201, sample.text
        sample_item = sample.json()
        assert sample_item["kind"] == "sample" and sample_item["stage"] == "sample"
        assert sample_item["stage_label"] == "个人范文"
        assert sample_item["char_count"] == 32
        assert sample_item["is_active"] is False

        draft_a = client.post(
            f"/api/projects/{pid}/materials",
            json={
                "kind": "template",
                "stage": "draft",
                "title": "正文模板A·冷峻短句",
                "content": "正文模板A内容：多用短句，少形容词，画面要冷。",
                "note": "正文生成参考。",
                "is_active": True,
            },
        )
        assert draft_a.status_code == 201, draft_a.text
        draft_a_id = draft_a.json()["id"]
        draft_b = client.post(
            f"/api/projects/{pid}/materials",
            json={
                "kind": "template",
                "stage": "draft",
                "title": "正文模板B·古典长句",
                "content": "正文模板B内容：句子舒展，意象绵密。",
                "is_active": False,
            },
        )
        assert draft_b.status_code == 201, draft_b.text
        draft_b_id = draft_b.json()["id"]

        polish = client.post(
            f"/api/projects/{pid}/materials",
            json={
                "kind": "template",
                "stage": "polish",
                "title": "润色模板A·克制",
                "content": "润色模板A内容：删掉套话，保留留白，对话要短。",
                "is_active": True,
            },
        )
        assert polish.status_code == 201, polish.text
        polish_id = polish.json()["id"]
        polish_b = client.post(
            f"/api/projects/{pid}/materials",
            json={
                "kind": "template",
                "stage": "polish",
                "title": "润色模板B·简练",
                "content": "润色模板B内容：只改赘词，不改语气。",
                "is_active": False,
            },
        )
        assert polish_b.status_code == 201, polish_b.text
        polish_b_id = polish_b.json()["id"]
        inspiration_tpl = client.post(
            f"/api/projects/{pid}/materials",
            json={
                "kind": "template",
                "stage": "inspiration",
                "title": "灵感模板·冷雾悬疑",
                "content": "灵感模板内容：用天气与旧物制造不安。",
                "is_active": True,
            },
        )
        assert inspiration_tpl.status_code == 201, inspiration_tpl.text
        general_tpl = client.post(
            f"/api/projects/{pid}/materials",
            json={
                "kind": "template",
                "stage": "general",
                "title": "通用模板·备用",
                "content": "通用模板内容：克制白描。",
                "is_active": True,
            },
        )
        assert general_tpl.status_code == 201, general_tpl.text

        # 同一环节只能选用一个：激活 B 后 A 自动取消
        activated = client.post(f"/api/projects/{pid}/materials/{draft_b_id}/activate")
        assert activated.status_code == 200, activated.text
        lib = activated.json()
        active_draft = lib["stats"]["active_by_stage"]["draft"]
        assert active_draft["id"] == draft_b_id
        by_id = {item["id"]: item for item in lib["items"]}
        assert by_id[draft_a_id]["is_active"] is False
        assert by_id[draft_b_id]["is_active"] is True

        # 激活润色 B 后 A 自动取消；激活范文
        activated_polish = client.post(
            f"/api/projects/{pid}/materials/{polish_b_id}/activate"
        ).json()
        assert activated_polish["stats"]["active_by_stage"]["polish"]["id"] == polish_b_id
        assert not any(
            item["id"] == polish_id and item["is_active"] for item in activated_polish["items"]
        )
        activated_sample = client.post(
            f"/api/projects/{pid}/materials/{sample_item['id']}/activate"
        ).json()
        assert activated_sample["stats"]["active_by_stage"]["sample"]["id"] == sample_item["id"]

        # 取消选用
        deactivated = client.post(
            f"/api/projects/{pid}/materials/{polish_b_id}/deactivate"
        )
        assert deactivated.status_code == 200, deactivated.text
        assert "polish" not in deactivated.json()["stats"]["active_by_stage"]
        # 重新选用 A 作为后续上下文验证的润色模板
        reactivated = client.post(
            f"/api/projects/{pid}/materials/{polish_id}/activate"
        ).json()
        assert reactivated["stats"]["active_by_stage"]["polish"]["id"] == polish_id

        # 更新与类型切换：个人范文改回风格模板自动落到 draft；再切回 sample
        temp_item = client.post(
            f"/api/projects/{pid}/materials",
            json={"kind": "sample", "title": "临时条目", "content": "临时内容。"},
        ).json()
        updated = client.patch(
            f"/api/projects/{pid}/materials/{temp_item['id']}",
            json={"title": "临时条目改名", "content": "改名后的内容。", "kind": "template"},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["kind"] == "template"
        assert updated.json()["stage"] == "draft"
        assert updated.json()["title"] == "临时条目改名"
        assert updated.json()["char_count"] == 7
        back_to_sample = client.patch(
            f"/api/projects/{pid}/materials/{temp_item['id']}",
            json={"kind": "sample", "stage": "draft"},
        )
        assert back_to_sample.status_code == 200, back_to_sample.text
        assert back_to_sample.json()["stage"] == "sample"
        # 交叉项目隔离
        assert (
            client.patch(
                f"/api/projects/{other_pid}/materials/{temp_item['id']}",
                json={"title": "越权"},
            ).status_code
            == 404
        )
        # 删除
        deleted = client.delete(f"/api/projects/{pid}/materials/{temp_item['id']}")
        assert deleted.status_code == 204, deleted.text
        assert client.delete(f"/api/projects/{pid}/materials/{temp_item['id']}").status_code == 404
        assert client.post(f"/api/projects/{pid}/materials/{temp_item['id']}/activate").status_code == 404
        assert client.get(f"/api/projects/{other_pid}/materials").json()["items"] == []

        # 种子数据与总览
        chapter_id, original_content = _seed_project_data(pid)
        overview = client.get(f"/api/projects/{pid}/overview").json()
        assert overview["materials"]["total_count"] == 7
        assert overview["materials"]["active_count"] == 5
        assert all(todo["key"] != "materials" for todo in overview["todos"])
        assert overall_has_todo(overview, "submission") is True

        # 项目 B 没有章节，不出现素材/投稿待办
        overview_other = client.get(f"/api/projects/{other_pid}/overview").json()
        assert all(todo["key"] not in {"materials", "submission"} for todo in overview_other["todos"])

        # ---------- 素材注入上下文 ----------
        context_res = client.get(f"/api/chapters/{chapter_id}/context")
        assert context_res.status_code == 200, context_res.text
        context_data = context_res.json()
        context_text = context_data["continuity_context"]
        stats = context_data["context_stats"]
        assert "创作素材参考" in context_text
        assert "正文模板B" in context_text
        assert "个人范文·雾港开头" in context_text
        assert "润色模板A" not in context_text
        assert "灵感模板" not in context_text
        assert stats["materials_included"] is True
        assert stats["materials_chars"] > 0
        assert "正文模板B·古典长句" in stats["material_titles"]
        assert "个人范文·雾港开头" in stats["material_titles"]
        assert stats["context_purpose"] == "draft"
        assert stats["total_chars"] <= stats["max_chars"]

        with Session(engine) as session:
            chapter = session.get(Chapter, chapter_id)
            # 修复/润色上下文使用润色模板 + 范文，不带正文模板
            polish_bundle = fact_service.build_continuity_bundle(
                session, pid, chapter, purpose="polish"
            )
            assert "润色风格参考" in polish_bundle["context"]
            assert "润色模板A" in polish_bundle["context"]
            assert "个人范文·雾港开头" in polish_bundle["context"]
            assert "正文模板B" not in polish_bundle["context"]
            assert polish_bundle["stats"]["context_purpose"] == "polish"
            assert "润色模板A·克制" in polish_bundle["stats"]["material_titles"]

            # 灵感参考上下文使用灵感模板
            inspiration_ref = inspiration_service.build_reference_context(session, pid)
            assert "灵感模板·冷雾悬疑" in inspiration_ref
            assert "灵感模板内容" in inspiration_ref
            assert "正文模板B" not in inspiration_ref
            assert "润色模板A" not in inspiration_ref

            # 长素材 + 小预算会截断
            long_item = materials_service.create_item(
                session,
                pid,
                type(
                    "P",
                    (),
                    {
                        "kind": "template",
                        "stage": "polish",
                        "title": "超长润色模板",
                        "content": "长句测试。" * 900,
                        "note": "预算测试",
                        "tags": "",
                        "is_active": True,
                    },
                )(),
            )
            small_bundle = fact_service.build_continuity_bundle(
                session, pid, chapter, max_chars=1000, purpose="polish"
            )
            assert len(small_bundle["context"]) <= 1000
            assert "超长润色模板" in small_bundle["context"]
            assert small_bundle["stats"]["materials_included"] is True
            direct_section, _direct_stats = materials_service.build_stage_materials_context(
                session,
                pid,
                "polish",
                include_sample=False,
                max_chars=500,
            )
            assert "已截断" in direct_section
            materials_service.delete_item(session, pid, long_item["id"])
            # 删除超长测试模板后恢复选用润色模板 A
            materials_service.activate_item(session, pid, polish_id)

        # ---------- 正文润色接口 ----------
        # 空内容章节
        empty_chapter = Chapter(project_id=pid, chapter_no=2, title="空白章", status="planned")
        with Session(engine) as session:
            session.add(empty_chapter)
            session.commit()
            session.refresh(empty_chapter)
            empty_chapter_id = empty_chapter.id
        no_content = client.post(f"/api/chapters/{empty_chapter_id}/polish", json={})
        assert no_content.status_code == 400, no_content.text
        assert "没有可润色的正文" in no_content.json()["detail"]

        # 不存在章节 / 锁定章节
        assert client.post("/api/chapters/no-such/polish", json={}).status_code == 404
        locked = client.put(f"/api/chapters/{chapter_id}/lock", json={"locked": True})
        assert locked.status_code == 200, locked.text
        locked_polish = client.post(f"/api/chapters/{chapter_id}/polish", json={})
        assert locked_polish.status_code == 409, locked_polish.text
        client.put(f"/api/chapters/{chapter_id}/lock", json={"locked": False})

        # 非法 material_id：个人范文 / 其他项目 / 不存在
        bad_sample = client.post(
            f"/api/chapters/{chapter_id}/polish",
            json={"material_id": sample_item["id"]},
        )
        assert bad_sample.status_code == 400, bad_sample.text
        bad_stage = client.post(
            f"/api/chapters/{chapter_id}/polish",
            json={"material_id": inspiration_tpl.json()["id"]},
        )
        assert bad_stage.status_code == 400, bad_stage.text
        assert (
            client.post(
                f"/api/chapters/{chapter_id}/polish",
                json={"material_id": "no-such-material"},
            ).status_code
            == 404
        )

        # 使用已选用润色模板 A + 范文润色
        CALLS.clear()
        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            polished = client.post(
                f"/api/chapters/{chapter_id}/polish",
                json={"instruction": "整体更克制，保留留白"},
            )
        assert polished.status_code == 200, polished.text
        result = polished.json()
        assert result["version"]["kind"] == "ai_polished"
        assert result["version"]["version_no"] == 2
        assert result["version"]["label"] == "AI 润色稿 v2"
        assert result["content_md"].startswith("润色后：")
        assert result["word_count"] > 0
        assert result["material_title"] == "润色模板A·克制"
        polish_prompt = _prompt(CALLS[0])
        assert "润色模板A内容" in polish_prompt
        assert "个人范文·雾港开头" in polish_prompt
        assert "正文模板B" not in polish_prompt
        assert "整体更克制，保留留白" in polish_prompt
        assert "施工蓝图" in polish_prompt
        content_res = client.get(f"/api/chapters/{chapter_id}/content").json()
        assert content_res["content_md"].startswith("润色后：")
        assert content_res["version_no"] == 2
        assert content_res["word_count"] == result["word_count"]

        # 使用未选用的润色模板 B 显式指定 + 不改动指令
        CALLS.clear()
        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            polished_b = client.post(
                f"/api/chapters/{chapter_id}/polish",
                json={"material_id": polish_b_id, "instruction": "再简练一些，只删赘词"},
            )
        assert polished_b.status_code == 200, polished_b.text
        result_b = polished_b.json()
        assert result_b["version"]["kind"] == "ai_polished"
        assert result_b["version"]["version_no"] == 3
        assert result_b["material_title"] == "润色模板B·简练"
        prompt_b = _prompt(CALLS[0])
        assert "润色模板B内容" in prompt_b
        assert "润色模板A内容" not in prompt_b
        assert "个人范文·雾港开头" in prompt_b

        # 模型返回与原文一致：409 且不新增版本
        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            same = client.post(
                f"/api/chapters/{chapter_id}/polish",
                json={"material_id": polish_b_id, "instruction": "本次不修改，只检查"},
            )
        assert same.status_code == 409, same.text
        assert "与当前正文一致" in same.json()["detail"]
        versions = client.get(f"/api/chapters/{chapter_id}/versions").json()
        assert len(versions) == 3

        # 模型异常：502，不新增版本
        with patch("app.llm.gateway.llm_gateway.chat", new=failing_chat):
            failed = client.post(f"/api/chapters/{chapter_id}/polish", json={})
        assert failed.status_code == 502, failed.text
        assert "润色模型调用失败" in failed.json()["detail"]
        assert len(client.get(f"/api/chapters/{chapter_id}/versions").json()) == 3

        with Session(engine) as session:
            traces = list(
                session.exec(
                    select(ModelTrace).where(ModelTrace.agent_name == "materials_polish_agent")
                ).all()
            )
            assert len(traces) >= 4
            assert any(t.status == "success" for t in traces)
            assert any(t.status == "failed" for t in traces)

        # 草稿生成与修复的上下文注入已通过 fact_service 与 /context 验证
        with Session(engine) as session:
            chapter = session.get(Chapter, chapter_id)
            draft_bundle = fact_service.build_continuity_bundle(
                session, pid, chapter, purpose="draft"
            )
            assert "正文模板B" in draft_bundle["context"]
            assert "润色模板A" not in draft_bundle["context"]

        # ---------- 投稿资料与 AI 投稿大纲 ----------
        empty_sub = client.get(f"/api/projects/{pid}/submission")
        assert empty_sub.status_code == 200, empty_sub.text
        sub_payload = empty_sub.json()
        assert sub_payload["profile"]["outline_md"] == ""
        assert sub_payload["stats"]["has_profile"] is False
        assert sub_payload["stats"]["has_outline"] is False
        assert sub_payload["stats"]["source_chapter_count"] == 2
        assert sub_payload["stats"]["written_chapter_count"] == 1
        assert sub_payload["stats"]["source_setting_count"] == 1
        assert sub_payload["stats"]["source_has_premise"] is True
        assert "尚未填写投稿资料" in sub_payload["rendered_md"]
        assert client.get("/api/projects/no-such/submission").status_code == 404

        # 空项目生成投稿大纲被拒绝
        empty_gen = client.post(f"/api/projects/{other_pid}/submission/generate", json={})
        assert empty_gen.status_code == 400, empty_gen.text
        assert "作品资料还太少" in empty_gen.json()["detail"]

        # 保存作品介绍字段（部分更新）
        saved_intro = client.put(
            f"/api/projects/{pid}/submission/profile",
            json={
                "pen_name": "  雾港   ",
                "contact": "qq:123456",
                "target_platform": "起点中文网",
                "genre_tags": "悬疑, 灯塔, 旧案",
                "word_count_note": "预计 30 万字",
                "completion_status": "连载中",
                "selling_points": "1. 灯塔潮汐倒计时\n2. 守夜人查十年旧案",
                "synopsis": "  灯塔守夜人周砚追查潮汐异常与十年旧案。 ",
                "notes": "先投编辑邮箱。",
            },
        )
        assert saved_intro.status_code == 200, saved_intro.text
        intro_payload = saved_intro.json()
        intro = intro_payload["profile"]
        assert intro["pen_name"] == "雾港"
        assert intro["synopsis"] == "灯塔守夜人周砚追查潮汐异常与十年旧案。"
        assert intro["outline_md"] == ""
        assert intro["ai_model_name"] == ""
        assert intro_payload["stats"]["has_profile"] is True
        assert intro_payload["stats"]["has_selling_points"] is True
        assert intro_payload["stats"]["has_synopsis"] is True
        assert intro_payload["stats"]["has_outline"] is False
        assert intro_payload["stats"]["filled_field_count"] == 9
        assert "作品卖点" in intro_payload["rendered_md"]
        assert "灯塔守夜人周砚" in intro_payload["rendered_md"]
        assert "投稿大纲" not in intro_payload["rendered_md"]

        # AI 生成：不自动写入投稿资料，只返回提案
        CALLS.clear()
        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            generated = client.post(
                f"/api/projects/{pid}/submission/generate",
                json={"instruction": "突出悬疑"},
            )
        assert generated.status_code == 200, generated.text
        gen = generated.json()
        assert gen["outline_md"].startswith("# 《素材投稿测试》投稿大纲")
        assert "## 一、作品名片" in gen["outline_md"]
        assert gen["model_name"] == "mock-model"
        assert gen["prompt_version"] == "submission_outline_v1"
        assert gen["generated_at"]
        assert gen["source_chapter_count"] == 2
        assert gen["source_volume_count"] == 1
        assert gen["source_setting_count"] == 1
        gen_prompt = _prompt(CALLS[0])
        assert "突出悬疑" in gen_prompt
        assert "灯塔守夜人周砚发现潮汐异常" in gen_prompt
        assert "旧港主带着另一半钥匙出现" in gen_prompt
        assert "夜潮停在礁石外" in gen_prompt
        assert "周砚（第1章，在场，位置：旧灯塔塔顶）" in gen_prompt
        assert "沉默寡言，熟悉潮汐与旧灯塔" in gen_prompt
        # 生成后资料未被自动覆盖
        after_gen = client.get(f"/api/projects/{pid}/submission").json()
        assert after_gen["profile"]["outline_md"] == ""
        assert after_gen["profile"]["ai_model_name"] == ""
        assert after_gen["stats"]["has_outline"] is False
        # 模型异常：502
        with patch("app.llm.gateway.llm_gateway.chat", new=failing_chat):
            gen_failed = client.post(f"/api/projects/{pid}/submission/generate", json={})
        assert gen_failed.status_code == 502, gen_failed.text
        assert "模型生成失败" in gen_failed.json()["detail"]

        # 作者确认保存：写入投稿大纲和 AI 元信息
        saved_outline = client.put(
            f"/api/projects/{pid}/submission/profile",
            json={
                "outline_md": gen["outline_md"],
                "ai_model_name": gen["model_name"],
                "ai_generated_at": gen["generated_at"],
            },
        )
        assert saved_outline.status_code == 200, saved_outline.text
        outline_payload = saved_outline.json()
        assert outline_payload["profile"]["outline_md"] == gen["outline_md"]
        assert outline_payload["profile"]["ai_model_name"] == "mock-model"
        assert outline_payload["profile"]["ai_generated_at"]
        assert outline_payload["stats"]["has_outline"] is True
        assert outline_payload["stats"]["filled_field_count"] == 10
        rendered = outline_payload["rendered_md"]
        assert rendered.startswith("# 《素材投稿测试》投稿资料")
        assert "## 投稿大纲" in rendered
        assert "### 《素材投稿测试》投稿大纲" in rendered
        assert "#### 一、作品名片" in rendered
        assert "## 作品卖点" in rendered
        # 总览待办消失、卡片摘要更新
        overview_after = client.get(f"/api/projects/{pid}/overview").json()
        assert all(todo["key"] != "submission" for todo in overview_after["todos"])
        assert overview_after["submission"]["has_outline"] is True
        assert overview_after["submission"]["has_synopsis"] is True

        # 复制文本来源于 rendered_md；导出 TXT / MD
        txt_res = client.get(f"/api/projects/{pid}/submission/export?fmt=txt")
        assert txt_res.status_code == 200, txt_res.text
        assert txt_res.text == rendered
        assert "text/plain" in txt_res.headers["content-type"]
        assert "attachment" in txt_res.headers["content-disposition"]
        assert "%E6%8A%95%E7%A8%BF%E8%B5%84%E6%96%99.txt" in txt_res.headers["content-disposition"]
        md_res = client.get(f"/api/projects/{pid}/submission/export?fmt=md")
        assert md_res.status_code == 200, md_res.text
        assert md_res.text == rendered
        assert "text/markdown" in md_res.headers["content-type"]

        # 清空单个字段，渲染随之更新
        cleared = client.put(
            f"/api/projects/{pid}/submission/profile",
            json={"synopsis": "   ", "author_intro": "作者雾港，悬疑爱好者。"},
        )
        assert cleared.status_code == 200, cleared.text
        cleared_payload = cleared.json()
        assert cleared_payload["profile"]["synopsis"] == ""
        assert cleared_payload["stats"]["has_synopsis"] is False
        assert "## 作品简介" not in cleared_payload["rendered_md"]
        assert "## 作者简介" in cleared_payload["rendered_md"]
        # 超长字段校验 422
        too_long = client.put(
            f"/api/projects/{pid}/submission/profile",
            json={"pen_name": "字" * 121},
        )
        assert too_long.status_code == 422, too_long.text

        # ---------- JSON 备份导出 / 导入兼容 ----------
        with Session(engine) as session:
            project = session.get(Project, pid)
            backup = build_full_export(session, project)
            assert len(backup["material_items"]) == 7
            assert len(backup["submission_profiles"]) == 1
            assert backup["submission_profiles"][0]["outline_md"] == gen["outline_md"]
            assert backup["submission_profiles"][0]["ai_model_name"] == "mock-model"
            assert any(row["is_active"] for row in backup["material_items"])

            imported = import_full_export(session, backup)
            assert imported["counts"]["material_items"] == 7
            assert imported["counts"]["submission_profiles"] == 1
            new_pid = imported["project"].id
            imported_lib = materials_service.build_library(session, new_pid)
            assert imported_lib["stats"]["total_count"] == 7
            assert imported_lib["stats"]["active_count"] == 5
            # 每个环节仍只保留一个已选用
            imported_active_stages = [
                item["stage"] for item in imported_lib["items"] if item["is_active"]
            ]
            assert len(imported_active_stages) == len(set(imported_active_stages)) == 5
            # ID 已重映射
            assert all(item["project_id"] == new_pid for item in imported_lib["items"])
            assert set(item["id"] for item in imported_lib["items"]).isdisjoint(
                set(item["id"] for item in backup["material_items"])
            )
            new_sub = client.get(f"/api/projects/{new_pid}/submission").json()
            assert new_sub["profile"]["pen_name"] == "雾港"
            assert new_sub["profile"]["outline_md"] == gen["outline_md"]
            assert new_sub["profile"]["ai_model_name"] == "mock-model"
            assert new_sub["profile"]["synopsis"] == ""  # 清空后的状态也一并恢复
            assert "作者雾港，悬疑爱好者" in new_sub["rendered_md"]

            # 旧备份缺少新字段时仍可导入
            old_backup = copy.deepcopy(backup)
            old_backup.pop("material_items")
            old_backup.pop("submission_profiles")
            old_imported = import_full_export(session, old_backup)
            assert old_imported["counts"]["material_items"] == 0
            assert old_imported["counts"]["submission_profiles"] == 0
            old_lib = materials_service.build_library(session, old_imported["project"].id)
            assert old_lib["stats"]["total_count"] == 0

        print("MATERIALS_SUBMISSION_FLOW_OK")


def overall_has_todo(overview: dict, key: str) -> bool:
    return any(todo.get("key") == key for todo in overview.get("todos", []))


if __name__ == "__main__":
    main()