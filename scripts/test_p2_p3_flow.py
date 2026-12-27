"""P2/P3 冒烟测试：临时 SQLite + 模拟模型，不访问真实模型。

覆盖：
1. 故事时间线（角色状态 / 伏笔事件 / 关系）与筛选；
2. 素材模板变量渲染、预览、未知变量校验；
3. DOCX / EPUB 稿件解析预览；
4. 拆书报告分页、搜索、对比；
5. 版本对比接口返回左右正文（并排视图数据基础）；
6. 卷目标注入章节蓝图与卷纲提示词；
7. 语义上下文召回开关与异步上下文注入。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_p2_p3_smoke.db"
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
from sqlmodel import Session, SQLModel  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Chapter,
    ChapterVersion,
    CharacterStateEvent,
    FactEvent,
    Project,
    ReverseAnalysisReport,
    SettingEntry,
    SettingRelationship,
    Volume,
    VolumeGoal,
)
from app.services import (  # noqa: E402
    materials_service,
    search_service,
)

SQLModel.metadata.create_all(engine)
client = TestClient(app)


def _p(prompt_messages) -> str:
    return "\n".join(str(item.get("content") or "") for item in prompt_messages)


def _make_docx(paragraphs: list[str]) -> bytes:
    body = "".join(
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def _make_epub(chapters: list[tuple[str, str]]) -> bytes:
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    manifest_items = []
    spine_items = []
    files = {}
    for index, (title, body) in enumerate(chapters, start=1):
        filename = f"ch{index}.xhtml"
        manifest_items.append(
            f'<item id="c{index}" href="{filename}" media-type="application/xhtml+xml"/>'
        )
        spine_items.append(f'<itemref idref="c{index}"/>')
        files[f"OEBPS/{filename}"] = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head><body>'
            f"<h2>{title}</h2><p>{body}</p></body></html>"
        )
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>测试书</dc:title></metadata>'
        f'<manifest>{"".join(manifest_items)}</manifest>'
        f'<spine>{"".join(spine_items)}</spine></package>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", opf)
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def main() -> None:
    project = client.post(
        "/api/projects",
        json={
            "title": "变量测试书",
            "genre": "悬疑",
            "sub_genre": "民国",
            "logline": "灯塔守夜人追查旧案",
            "style_guide": "克制白描",
        },
    ).json()
    pid = project["id"]
    assert pid

    with Session(engine) as session:
        volume = Volume(project_id=pid, title="第一卷 雾港", order_index=1)
        session.add(volume)
        session.commit()
        session.refresh(volume)
        goal = VolumeGoal(
            project_id=pid,
            volume_id=volume.id,
            title="第一卷目标",
            goal="周砚查明旧钟秘密",
            plot_direction="从守夜到追查",
            progression="逐步揭开",
            ending_hook="钟声来源反转",
            status="confirmed",
            order_index=1,
        )
        session.add(goal)
        ch1 = Chapter(
            project_id=pid,
            volume_id=volume.id,
            chapter_no=1,
            title="雾夜来客",
            summary="陌生人递来铜钥匙",
            target_words=3000,
            blueprint_json=json.dumps({"function_type": "advance", "goal": "接引人物"}),
            blueprint_status="approved",
            status="drafted",
        )
        ch2 = Chapter(
            project_id=pid,
            volume_id=volume.id,
            chapter_no=2,
            title="旧钟作响",
            summary="钟楼里发现旧案线索",
            target_words=2800,
            blueprint_json=json.dumps({"function_type": "breath"}),
            blueprint_status="approved",
        )
        session.add(ch1)
        session.add(ch2)
        session.commit()
        session.refresh(ch1)
        session.refresh(ch2)
        v1 = ChapterVersion(
            chapter_id=ch1.id,
            version_no=1,
            label="初稿",
            kind="manual_save",
            content_md="第一版：夜雾漫上码头。",
            content_hash=hashlib.sha256("第一版：夜雾漫上码头。".encode()).hexdigest(),
        )
        v2 = ChapterVersion(
            chapter_id=ch1.id,
            version_no=2,
            label="修订稿",
            kind="ai_fixed",
            content_md="第二版：夜雾漫上码头，灯火摇晃。",
            content_hash=hashlib.sha256("第二版：夜雾漫上码头，灯火摇晃。".encode()).hexdigest(),
        )
        session.add(v1)
        session.add(v2)
        session.commit()
        session.refresh(v1)
        session.refresh(v2)
        ch1.current_version_id = v2.id
        ch2.current_version_id = None
        session.add(ch1)

        char = SettingEntry(
            project_id=pid, category="character", name="周砚", role="主角", status="active"
        )
        other = SettingEntry(
            project_id=pid, category="item", name="铜钥匙", status="active"
        )
        session.add(char)
        session.add(other)
        session.commit()
        session.refresh(char)
        session.refresh(other)
        session.add(
            CharacterStateEvent(
                project_id=pid,
                entry_id=char.id,
                chapter_id=ch1.id,
                chapter_no=1,
                status="active",
                location="雾港灯塔",
                summary="周砚接下铜钥匙",
            )
        )
        session.add(
            CharacterStateEvent(
                project_id=pid,
                entry_id=char.id,
                chapter_id=ch2.id,
                chapter_no=2,
                status="dead",
                summary="记录中误写周砚死亡",
            )
        )
        session.add(
            FactEvent(
                project_id=pid,
                chapter_id=ch1.id,
                event_type="foreshadow_plant",
                content="埋下旧钟伏笔",
                payload_json=json.dumps({"foreshadow_title": "旧钟", "foreshadow_key": "old_bell"}),
                status="confirmed",
            )
        )
        session.add(
            FactEvent(
                project_id=pid,
                chapter_id=ch2.id,
                event_type="foreshadow_recover",
                content="旧钟伏笔回收",
                payload_json=json.dumps({"foreshadow_title": "旧钟", "foreshadow_key": "old_bell"}),
                status="confirmed",
            )
        )
        session.add(
            SettingRelationship(
                project_id=pid,
                source_id=char.id,
                target_id=other.id,
                relation_type="owns",
                description="周砚持有铜钥匙",
                status="active",
            )
        )
        report1 = ReverseAnalysisReport(
            project_id=pid,
            title="《雾港》拆书报告·初版",
            content_md="# 一、整体结构\n\n节奏偏慢。\n\n## 人物\n\n主角动机清楚。\n",
            stats_json=json.dumps({"chapters": 10, "words": 30000}),
        )
        report2 = ReverseAnalysisReport(
            project_id=pid,
            title="《雾港》拆书报告·修订",
            content_md="# 一、整体结构\n\n节奏更紧凑。\n\n## 人物\n\n主角动机清楚。\n\n## 伏笔\n\n旧钟伏笔形成闭环。\n",
            stats_json=json.dumps({"chapters": 12, "words": 36000}),
        )
        session.add(report1)
        session.add(report2)
        session.commit()
        session.refresh(report1)
        session.refresh(report2)
        report1_id, report2_id = report1.id, report2.id
        ch1_id, ch2_id = ch1.id, ch2.id
        v1_id, v2_id = v1.id, v2.id
        entry_id = char.id

    # ---------- 1. 故事时间线 ----------
    tl = client.get(f"/api/projects/{pid}/story-timeline")
    assert tl.status_code == 200, tl.text
    data = tl.json()
    assert data["total"] == 5, data
    assert data["stats"]["character"] == 2
    assert data["stats"]["foreshadow"] == 2
    assert data["stats"]["relationship"] == 1
    assert data["stats"]["warning_count"] >= 2, data["stats"]
    assert data["stats"]["unbound_count"] == 1
    types = [item["type"] for item in data["items"]]
    assert types[0] in {"character", "foreshadow"}
    char_only = client.get(f"/api/projects/{pid}/story-timeline?type=character").json()
    assert char_only["total"] == 2 and all(i["type"] == "character" for i in char_only["items"])
    searched = client.get(f"/api/projects/{pid}/story-timeline?q=旧钟").json()
    assert searched["total"] == 3, searched  # 两条伏笔 + 第2章标题“旧钟作响”的角色状态
    ranged = client.get(f"/api/projects/{pid}/story-timeline?chapter_from=2&chapter_to=2").json()
    assert ranged["total"] >= 1 and all(
        item.get("chapter_no") == 2 for item in ranged["items"] if item.get("chapter_no") is not None
    )
    paged = client.get(f"/api/projects/{pid}/story-timeline?limit=2&offset=0").json()
    assert len(paged["items"]) == 2 and paged["total"] == 5

    # ---------- 2. 素材模板变量 ----------
    created = client.post(
        f"/api/projects/{pid}/materials",
        json={
            "kind": "template",
            "stage": "draft",
            "title": "短句模板·{{project_title}}",
            "content": "《{{project_title}}》第{{chapter_no}}章《{{chapter_title}}》目标：{{chapter_summary}}；功能：{{chapter_function}}；卷目标：{{volume_goal}}。保持短句。",
            "note": "适用卷：{{volume_title}}",
            "is_active": True,
        },
    )
    assert created.status_code == 201, created.text
    material = created.json()
    assert material["variables_used"] == [
        "project_title",
        "chapter_no",
        "chapter_title",
        "chapter_summary",
        "chapter_function",
        "volume_goal",
    ], material
    bad = client.post(
        f"/api/projects/{pid}/materials",
        json={"kind": "template", "stage": "draft", "title": "坏变量", "content": "{{unknown_var}}"},
    )
    assert bad.status_code == 400 and "不支持的变量" in bad.text, bad.text
    preview = client.post(
        f"/api/projects/{pid}/materials/preview",
        json={
            "title": material["title"],
            "content": material["content"],
            "note": material["note"],
            "stage": "draft",
            "chapter_id": ch1_id,
        },
    )
    assert preview.status_code == 200, preview.text
    pv = preview.json()
    assert "《变量测试书》第1章《雾夜来客》" in pv["rendered_content"], pv
    assert "推进章" in pv["rendered_content"], pv
    assert "周砚查明旧钟秘密" in pv["rendered_content"], pv
    assert pv["rendered_title"] == "短句模板·变量测试书"
    assert "第一卷 雾港" in pv["rendered_note"]
    assert pv["unknown_variables"] == []
    with Session(engine) as session:
        chapter_obj = session.get(Chapter, ch1_id)
        section, stats = materials_service.build_stage_materials_context(
            session, pid, "draft", chapter=chapter_obj
        )
    assert "《变量测试书》第1章《雾夜来客》" in section, section
    assert "short" not in section.lower()
    assert "chapter_title" in stats.get("variables_used", []), stats
    assert "{{" not in section, "渲染后不应遗留已支持变量"

    # ---------- 3. DOCX / EPUB 导入预览 ----------
    docx_bytes = _make_docx(
        [
            "第一章 雾港",
            "夜雾漫上码头，周砚提着灯走向灯塔。",
            "第二章 旧钟",
            "钟楼里传来十三下钟声。",
        ]
    )
    res = client.post(
        f"/api/projects/{pid}/manuscript/preview",
        files={"file": ("雾港.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert res.status_code == 200, res.text
    docx_preview = res.json()
    assert docx_preview["detected_count"] == 2, docx_preview
    assert docx_preview["source_format"] == "docx"
    assert docx_preview["chapters"][0]["title"] == "第一章 雾港"
    assert "周砚提着灯" in docx_preview["chapters"][0]["excerpt"]

    epub_bytes = _make_epub(
        [
            ("第一章 潮声", "潮声在礁石外停下，周砚听见旧钟敲响。"),
            ("第二章 钥匙", "铜钥匙在灯下泛着冷光。"),
        ]
    )
    res = client.post(
        f"/api/projects/{pid}/manuscript/preview",
        files={"file": ("雾港.epub", epub_bytes, "application/epub+zip")},
    )
    assert res.status_code == 200, res.text
    epub_preview = res.json()
    assert epub_preview["detected_count"] == 2, epub_preview
    assert epub_preview["source_format"] == "epub"
    assert "潮声" in epub_preview["chapters"][0]["title"], epub_preview
    assert "铜钥匙" in epub_preview["chapters"][1]["excerpt"]

    bad_file = client.post(
        f"/api/projects/{pid}/manuscript/preview",
        files={"file": ("损坏.docx", b"not-a-zip", "application/octet-stream")},
    )
    assert bad_file.status_code == 400 and "Word" in bad_file.text, bad_file.text
    wrong_ext = client.post(
        f"/api/projects/{pid}/manuscript/preview",
        files={"file": ("旧格式.doc", b"legacy", "application/msword")},
    )
    assert wrong_ext.status_code == 400, wrong_ext.text

    # ---------- 4. 拆书报告分页与对比 ----------
    paged = client.get(f"/api/projects/{pid}/reverse-analysis/reports/paged?offset=0&limit=1")
    assert paged.status_code == 200, paged.text
    pd = paged.json()
    assert pd["total"] == 2 and len(pd["items"]) == 1, pd
    searched = client.get(
        f"/api/projects/{pid}/reverse-analysis/reports/paged", params={"q": "修订"}
    ).json()
    assert searched["total"] == 1 and "修订" in searched["items"][0]["title"]
    compared = client.get(
        f"/api/projects/{pid}/reverse-analysis/reports/compare",
        params={"left_id": report1_id, "right_id": report2_id},
    )
    assert compared.status_code == 200, compared.text
    cmp_data = compared.json()
    assert cmp_data["summary"]["added_headings"] == ["伏笔"], cmp_data["summary"]
    assert cmp_data["summary"]["stats_changes"]["chapters"]["delta"] == 2
    assert cmp_data["diff"]["stats"]["has_changes"] is True

    # ---------- 5. 版本对比数据包含正文 ----------
    vc = client.get(
        f"/api/chapters/{ch1_id}/versions/compare",
        params={"left_version_id": v1_id, "right_version_id": v2_id},
    )
    assert vc.status_code == 200, vc.text
    vcd = vc.json()
    assert vcd["left"]["content_md"] == "第一版：夜雾漫上码头。"
    assert vcd["right"]["content_md"] == "第二版：夜雾漫上码头，灯火摇晃。"

    # ---------- 6. 卷目标联动提示词 ----------
    from app.agents.blueprint_agent import BlueprintAgent
    from app.agents.planning_agent import PlanningAgent

    with Session(engine) as session:
        proj = session.get(Project, pid)
        goal_ctx = __import__(
            "app.services.inspiration_service", fromlist=["build_project_volume_goals_context"]
        ).build_project_volume_goals_context(session, pid)
        chapter_obj = session.get(Chapter, ch1_id)
        chapter_goal_ctx = __import__(
            "app.services.inspiration_service", fromlist=["build_chapter_volume_goal_context"]
        ).build_chapter_volume_goal_context(session, chapter_obj)
    assert "周砚查明旧钟秘密" in goal_ctx
    assert "周砚查明旧钟秘密" in chapter_goal_ctx
    l2_messages = PlanningAgent.build_l2_messages(
        proj, "# L1 总纲", "继续", volume_goal_context=goal_ctx
    )
    assert "周砚查明旧钟秘密" in _p(l2_messages)
    plan_messages = PlanningAgent.build_chapter_plan_messages(
        proj, "# L1 总纲", "# L2 卷纲", 3, None, volume_goal_context=goal_ctx
    )
    assert "周砚查明旧钟秘密" in _p(plan_messages)
    bp_messages = BlueprintAgent.build_messages(
        proj,
        chapter_obj,
        "# L1 总纲",
        "# L2 卷纲",
        setting_context="设定",
        volume_goal_context=chapter_goal_ctx,
    )
    assert "周砚查明旧钟秘密" in _p(bp_messages)
    assert "服务于上述卷目标" in _p(bp_messages)

    # ---------- 7. 语义上下文召回 ----------
    # 7a. 设置保存布尔开关
    gs = client.get("/api/generation-settings").json()
    config = gs.get("config") or {}
    config["context_semantic_enabled"] = True
    saved = client.put("/api/generation-settings", json={"config": config})
    assert saved.status_code == 200, saved.text
    assert saved.json()["config"]["context_semantic_enabled"] is True

    # 7b. 使用 mock 语义结果验证上下文注入
    fake_semantic = {
        "items": [
            {
                "chapter_id": ch1_id,
                "chapter_no": 1,
                "chapter_title": "雾夜来客",
                "version_id": v2_id,
                "version_no": 2,
                "snippet": "夜雾漫上码头，陌生人递来铜钥匙。",
                "score": 0.9,
            },
            {
                "chapter_id": ch2_id,
                "chapter_no": 2,
                "chapter_title": "旧钟作响",
                "version_id": "x",
                "version_no": 1,
                "snippet": "当前章节不应出现在召回中",
            },
        ],
        "semantic": {
            "applied": True,
            "fallback": False,
            "cached": False,
            "interpretation": "查询前文铜钥匙线索",
            "keywords": ["铜钥匙", "码头"],
            "notice": "",
        },
    }

    with Session(engine) as session:
        chapter_obj = session.get(Chapter, ch2_id)
        from app.services import fact_service

        with patch.object(
            search_service,
            "search_project_content_semantic",
            new=AsyncMock(return_value=fake_semantic),
        ):
            import asyncio

            bundle = asyncio.run(
                fact_service.build_continuity_bundle_async(session, pid, chapter_obj, max_chars=4000)
            )
    context_text = bundle.get("context") or ""
    stats = bundle.get("stats") or {}
    assert "AI 语义召回的相关前文" in context_text, context_text
    assert "铜钥匙" in context_text
    assert "当前章节不应出现在召回中" not in context_text
    sem_stats = stats.get("semantic_recall") or {}
    assert sem_stats.get("enabled") is True and sem_stats.get("applied") is True, sem_stats
    assert sem_stats.get("included", 0) >= 1, sem_stats

    # 7c. 关闭开关后不再调用语义检索
    config["context_semantic_enabled"] = False
    client.put("/api/generation-settings", json={"config": config})
    with Session(engine) as session:
        chapter_obj = session.get(Chapter, ch2_id)
        mocked = AsyncMock(side_effect=AssertionError("关闭时不应调用语义检索"))
        with patch.object(
            search_service, "search_project_content_semantic", new=mocked
        ):
            import asyncio

            bundle = asyncio.run(
                fact_service.build_continuity_bundle_async(session, pid, chapter_obj, max_chars=4000)
            )
    assert (bundle.get("stats") or {}).get("semantic_recall", {}).get("enabled") is False

    # 7d. 接口上下文端点
    ctx = client.get(f"/api/chapters/{ch2_id}/context")
    assert ctx.status_code == 200, ctx.text
    ctx_data = ctx.json()
    assert (ctx_data.get("context_stats") or {}).get("semantic_recall") is not None, ctx_data

    print("P2_P3_FLOW_OK")
    print("story_timeline:", data["stats"])
    print("materials_variables_used:", material["variables_used"])
    print("docx_chapters:", docx_preview["detected_count"], "epub_chapters:", epub_preview["detected_count"])
    print("reverse_compare_added_headings:", cmp_data["summary"]["added_headings"])
    print("semantic_recall:", sem_stats)


if __name__ == "__main__":
    main()