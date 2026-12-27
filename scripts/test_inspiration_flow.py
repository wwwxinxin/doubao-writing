"""灵感策划 / 总概要审改 / 卷目标模块冒烟测试：临时 SQLite + 模拟模型。"""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_inspiration_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, SQLModel, select  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    ModelTrace,
    Outline,
    Project,
    SettingEntry,
    Volume,
    VolumeGoal,
)
from app.services.export_service import build_full_export  # noqa: E402
from app.services.import_service import import_full_export  # noqa: E402

calls: list[list[dict]] = []


async def fake_chat(messages, **kwargs):
    prompt = "\n".join(str(item.get("content") or "") for item in messages)
    calls.append(messages)
    assert kwargs.get("json_mode") is True
    if "把全书构思拆解为可执行" in prompt:
        assert "周砚" in prompt
        assert "手建卷" in prompt
        assert "双线并进" in prompt
        assert "目标卷数：2" in prompt
        return (
            json.dumps(
                {
                    "volumes": [
                        {
                            "title": "潮汐之门",
                            "goal": "查明灯塔潮汐异常背后的旧案",
                            "plot_direction": "守夜人遇袭，线索指向港务局",
                            "progression": "前段立谜，中段围城，后段反攻",
                            "ending_hook": "旧港主带着另一半钥匙出现",
                        },
                        {
                            "title": "长夜回声",
                            "goal": "在旧港全面封锁前完成真相取证",
                            "plot_direction": "主角团分裂，内鬼线浮出",
                            "progression": "双线并进，最终汇合于灯塔顶层",
                            "ending_hook": "主角发现自己才是钥匙的容器",
                        },
                    ]
                },
                ensure_ascii=False,
            ),
            {"prompt_tokens": 500, "completion_tokens": 220, "total_tokens": 720},
        )
    assert "资深长篇小说策划编辑" in prompt
    assert "让开篇冲突更早出现" in prompt
    assert "周砚" in prompt
    assert "灯塔" in prompt
    assert "让开篇冲突更早出现" in prompt and "本次修改要求" in prompt
    return (
        json.dumps(
            {
                "overall": "核心创意清晰，但冲突进入得偏晚。",
                "strengths": ["灯塔守夜人与旧案有辨识度", "双线设定有张力"],
                "weaknesses": ["开篇缺少迫近危机", "主角目标不够具体"],
                "suggestions": ["第一章就抛出停船倒计时", "把周砚的失踪与潮汐绑定"],
                "revised_premise": "修改稿：灯塔守夜人周砚在停船倒计时前查出潮汐异常，与旧港主展开正面对决。",
            },
            ensure_ascii=False,
        ),
        {"prompt_tokens": 350, "completion_tokens": 160, "total_tokens": 510},
    )


async def bad_json_chat(messages, **kwargs):
    return ("不是 JSON 的模型输出", {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})


def main() -> None:
    SQLModel.metadata.create_all(engine)

    with TestClient(app) as client:
        created = client.post(
            "/api/projects",
            json={"title": "灵感测试", "genre": "悬疑", "logline": "灯塔潮汐与失踪旧案。"},
        )
        assert created.status_code == 201, created.text
        pid = created.json()["id"]

        other = client.post("/api/projects", json={"title": "另一本"})
        assert other.status_code == 201, other.text
        other_pid = other.json()["id"]

        # 空状态与总览提醒
        empty = client.get(f"/api/projects/{pid}/inspiration")
        assert empty.status_code == 200, empty.text
        payload = empty.json()
        assert payload["project_id"] == pid
        assert payload["profile"]["premise"] == ""
        assert payload["revisions"] == []
        assert payload["volume_goals"] == []
        assert payload["volumes"] == []
        assert payload["proposal"] is None
        assert payload["stats"]["has_premise"] is False
        assert payload["stats"]["volume_goal_count"] == 0
        assert client.get("/api/projects/no-such/inspiration").status_code == 404

        overview = client.get(f"/api/projects/{pid}/overview").json()
        assert overview["inspiration"]["has_premise"] is False
        assert any(todo["key"] == "inspiration" for todo in overview["todos"])

        no_premise = client.post(
            f"/api/projects/{pid}/inspiration/premise/review", json={}
        )
        assert no_premise.status_code == 400, no_premise.text
        assert "总概要" in no_premise.json()["detail"]
        no_premise_plan = client.post(
            f"/api/projects/{pid}/inspiration/volume-goals/generate",
            json={"volume_count": 2},
        )
        assert no_premise_plan.status_code == 400, no_premise_plan.text

        # 保存总概要，去掉首尾空白
        premise = "  灯塔守夜人周砚发现潮汐异常，追查一桩十年旧案。  "
        saved = client.put(
            f"/api/projects/{pid}/inspiration/profile",
            json={
                "premise": premise,
                "protagonist": "周砚，守夜人",
                "core_conflict": "停船倒计时与旧港主的阻挠",
                "desired_direction": "开放但完成主线闭环的结局",
            },
        )
        assert saved.status_code == 200, saved.text
        profile = saved.json()
        assert profile["premise"] == premise.strip()
        assert profile["protagonist"] == "周砚，守夜人"
        assert profile["premise_chars"] == len("".join(premise.split()))
        assert profile["updated_at"] is not None

        overview_after = client.get(f"/api/projects/{pid}/overview").json()
        assert overview_after["inspiration"]["has_premise"] is True
        assert not any(todo["key"] == "inspiration" for todo in overview_after["todos"])

        # 手工分卷 + 参考资料（设定、L1 草稿）
        volume_resp = client.post(
            f"/api/projects/{pid}/volumes",
            json={"title": "第一卷 手建卷", "summary": "守夜人初遇潮汐异常。"},
        )
        assert volume_resp.status_code == 201, volume_resp.text
        manual_volume_id = volume_resp.json()["id"]
        with Session(engine) as session:
            session.add(
                SettingEntry(
                    project_id=pid,
                    category="character",
                    name="周砚",
                    summary="灯塔守夜人，怕水却必须出海。",
                )
            )
            session.add(
                Outline(
                    project_id=pid,
                    level="L1",
                    version_no=1,
                    title="总纲草稿",
                    content_md="# 总纲\n灯塔潮汐异常与十年前沉船旧案有关。",
                    status="draft",
                )
            )
            session.commit()

        payload = client.get(f"/api/projects/{pid}/inspiration").json()
        assert payload["stats"]["existing_volume_count"] == 1
        assert payload["stats"]["volume_without_goal_count"] == 1
        assert payload["stats"]["setting_count"] == 1
        assert payload["stats"]["l1_status"] == "draft"
        assert payload["volumes"][0]["id"] == manual_volume_id
        assert payload["volumes"][0]["goal_id"] is None

        # AI 概要审改：只保存审改记录，不直接覆盖作者总概要
        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            reviewed = client.post(
                f"/api/projects/{pid}/inspiration/premise/review",
                json={"instruction": "让开篇冲突更早出现"},
            )
        assert reviewed.status_code == 200, reviewed.text
        review_data = reviewed.json()
        revision = review_data["revision"]
        assert revision["prompt_version"] == "inspiration_premise_v1"
        assert revision["instruction"] == "让开篇冲突更早出现"
        assert revision["input_premise"] == premise.strip()
        assert "修改稿" in revision["revised_premise"]
        assert revision["adopted_at"] is None
        assert "总体判断" in revision["review_md"]
        assert "可以保留" in revision["review_md"]
        assert "需要补强" in revision["review_md"]
        assert "修改建议" in revision["review_md"]
        assert review_data["profile"]["premise"] == premise.strip()

        # 采用审改稿
        adopted = client.post(
            f"/api/projects/{pid}/inspiration/revisions/{revision['id']}/adopt"
        )
        assert adopted.status_code == 200, adopted.text
        adopted_data = adopted.json()
        assert adopted_data["profile"]["premise"] == revision["revised_premise"]
        assert adopted_data["revision"]["adopted_at"] is not None
        assert (
            client.post(
                f"/api/projects/{other_pid}/inspiration/revisions/{revision['id']}/adopt"
            ).status_code
            == 404
        )

        # 模型返回非 JSON：记录 parse_error，不产生审改记录
        with patch("app.llm.gateway.llm_gateway.chat", new=bad_json_chat):
            bad = client.post(f"/api/projects/{pid}/inspiration/premise/review", json={})
        assert bad.status_code == 502, bad.text
        assert "无法解析" in bad.json()["detail"]
        with Session(engine) as session:
            traces = list(
                session.exec(
                    select(ModelTrace).where(ModelTrace.project_id == pid)
                ).all()
            )
            assert any(
                trace.agent_name == "inspiration_premise_agent"
                and trace.status == "parse_error"
                for trace in traces
            )

        # 卷目标参数校验
        for bad_count in (0, 9):
            bad_plan = client.post(
                f"/api/projects/{pid}/inspiration/volume-goals/generate",
                json={"volume_count": bad_count},
            )
            assert bad_plan.status_code == 422, (bad_count, bad_plan.text)
        assert (
            client.post(
                f"/api/projects/{other_pid}/inspiration/volume-goals/generate",
                json={"volume_count": 2},
            ).status_code
            == 400
        )

        # AI 推演卷目标 → 保存为提案，不自动改分卷
        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            planned = client.post(
                f"/api/projects/{pid}/inspiration/volume-goals/generate",
                json={"instruction": "双线并进", "volume_count": 2},
            )
        assert planned.status_code == 200, planned.text
        planned_data = planned.json()
        proposal = planned_data["proposal"]
        assert proposal["volume_count"] == 2
        assert len(proposal["items"]) == 2
        assert proposal["items"][0]["title"] == "潮汐之门"
        assert proposal["items"][1]["ending_hook"] == "主角发现自己才是钥匙的容器"
        assert proposal["instruction"] == "双线并进"
        assert proposal["generated_at"]

        mid = client.get(f"/api/projects/{pid}/inspiration").json()
        assert mid["proposal"]["items"][0]["title"] == "潮汐之门"
        assert mid["stats"]["has_proposal"] is True
        assert len(mid["volume_goals"]) == 0
        assert len(mid["volumes"]) == 1

        # 放弃提案
        dismissed = client.delete(
            f"/api/projects/{pid}/inspiration/volume-goals/proposal"
        )
        assert dismissed.status_code == 200, dismissed.text
        assert dismissed.json()["proposal"] is None
        no_proposal_adopt = client.post(
            f"/api/projects/{pid}/inspiration/volume-goals/adopt"
        )
        assert no_proposal_adopt.status_code == 400, no_proposal_adopt.text

        # 重新生成并采用：复用已有分卷，补齐缺失分卷
        with patch("app.llm.gateway.llm_gateway.chat", new=fake_chat):
            replanned = client.post(
                f"/api/projects/{pid}/inspiration/volume-goals/generate",
                json={"instruction": "双线并进", "volume_count": 2},
            )
        assert replanned.status_code == 200, replanned.text
        adopted_plan = client.post(
            f"/api/projects/{pid}/inspiration/volume-goals/adopt"
        )
        assert adopted_plan.status_code == 200, adopted_plan.text
        plan_data = adopted_plan.json()
        assert plan_data["proposal"] is None
        assert plan_data["stats"]["confirmed_goal_count"] == 2
        assert plan_data["stats"]["existing_volume_count"] == 2
        assert plan_data["stats"]["volume_without_goal_count"] == 0
        goals = plan_data["volume_goals"]
        assert len(goals) == 2
        assert goals[0]["volume_id"] == manual_volume_id
        assert goals[0]["volume_title"] == "第一卷 手建卷"
        assert goals[0]["title"] == "潮汐之门"
        assert goals[0]["status"] == "confirmed"
        assert goals[0]["source"] == "ai"
        assert goals[1]["volume_title"] == "长夜回声"
        assert goals[1]["order_index"] == 1
        with Session(engine) as session:
            volumes = list(
                session.exec(select(Volume).where(Volume.project_id == pid)).all()
            )
            assert len(volumes) == 2
            assert volumes[0].id == manual_volume_id
            assert volumes[0].title == "第一卷 手建卷"
            assert volumes[1].title == "长夜回声"
            assert len(
                list(session.exec(select(VolumeGoal).where(VolumeGoal.project_id == pid)).all())
            ) == 2

        overview_final = client.get(f"/api/projects/{pid}/overview").json()
        assert overview_final["inspiration"]["confirmed_goal_count"] == 2
        assert overview_final["inspiration"]["premise_chars"] > 0
        assert not any(todo["key"] == "inspiration" for todo in overview_final["todos"])

        # 已确认卷目标注入所属分卷章节的连续性上下文
        chapter_resp = client.post(
            f"/api/chapters/project/{pid}",
            json={"title": "第一章 潮汐钟", "volume_id": manual_volume_id},
        )
        assert chapter_resp.status_code == 201, chapter_resp.text
        chapter_id = chapter_resp.json()["id"]
        context = client.get(f"/api/chapters/{chapter_id}/context").json()
        assert context["context_stats"]["volume_goal_included"] is True
        assert "本卷目标" in context["continuity_context"]
        assert "查明灯塔潮汐异常背后的旧案" in context["continuity_context"]
        assert "旧港主带着另一半钥匙出现" in context["continuity_context"]

        # 手工卷目标 CRUD 与错误分支
        manual = client.post(
            f"/api/projects/{pid}/inspiration/volume-goals",
            json={
                "title": "番外卷",
                "goal": "补完配角前史",
                "plot_direction": "双视角补充",
                "progression": "三段回忆",
                "ending_hook": "回到主线",
            },
        )
        assert manual.status_code == 201, manual.text
        manual_goal = manual.json()
        assert manual_goal["status"] == "draft"
        assert manual_goal["source"] == "manual"
        assert manual_goal["order_index"] == 2
        duplicate = client.post(
            f"/api/projects/{pid}/inspiration/volume-goals",
            json={"volume_id": manual_volume_id, "title": "重复卷目标"},
        )
        assert duplicate.status_code == 409, duplicate.text
        bad_status = client.post(
            f"/api/projects/{pid}/inspiration/volume-goals",
            json={"title": "错误状态", "status": "done"},
        )
        assert bad_status.status_code == 422
        patched = client.patch(
            f"/api/projects/{pid}/inspiration/volume-goals/{manual_goal['id']}",
            json={"goal": "补完旧港主前史", "status": "confirmed"},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["goal"] == "补完旧港主前史"
        assert patched.json()["status"] == "confirmed"
        assert (
            client.patch(
                f"/api/projects/{other_pid}/inspiration/volume-goals/{manual_goal['id']}",
                json={"goal": "跨项目"},
            ).status_code
            == 404
        )
        deleted = client.delete(
            f"/api/projects/{pid}/inspiration/volume-goals/{manual_goal['id']}"
        )
        assert deleted.status_code == 204, deleted.text
        assert len(client.get(f"/api/projects/{pid}/inspiration").json()["volume_goals"]) == 2

        # 模型调用记录
        with Session(engine) as session:
            traces = list(
                session.exec(
                    select(ModelTrace).where(ModelTrace.project_id == pid)
                ).all()
            )
            assert sum(1 for t in traces if t.agent_name == "inspiration_volume_agent" and t.status == "success") == 2
            assert sum(1 for t in traces if t.agent_name == "inspiration_premise_agent" and t.status == "success") == 1

        # JSON 备份导出导入：保留总概要、审改历史与卷目标，并重映射分卷 ID
        with Session(engine) as session:
            project = session.get(Project, pid)
            assert project is not None
            backup = build_full_export(session, project)
            assert len(backup["inspiration_profiles"]) == 1
            assert len(backup["inspiration_revisions"]) == 1
            assert len(backup["volume_goals"]) == 2
            imported = import_full_export(session, backup)
            assert imported["counts"]["inspiration_profiles"] == 1
            assert imported["counts"]["inspiration_revisions"] == 1
            assert imported["counts"]["volume_goals"] == 2
            new_pid = imported["project"].id
            imported_goals = list(
                session.exec(
                    select(VolumeGoal).where(VolumeGoal.project_id == new_pid)
                ).all()
            )
            assert len(imported_goals) == 2
            assert all(goal.volume_id for goal in imported_goals)
            imported_volumes = list(
                session.exec(select(Volume).where(Volume.project_id == new_pid)).all()
            )
            assert {v.id for v in imported_volumes} >= {g.volume_id for g in imported_goals}

            old_backup = copy.deepcopy(backup)
            for key in ("inspiration_profiles", "inspiration_revisions", "volume_goals"):
                old_backup.pop(key, None)
            old_imported = import_full_export(session, old_backup)
            assert old_imported["counts"]["inspiration_profiles"] == 0
            assert old_imported["counts"]["inspiration_revisions"] == 0
            assert old_imported["counts"]["volume_goals"] == 0

        imported_payload = client.get(f"/api/projects/{new_pid}/inspiration").json()
        assert imported_payload["profile"]["premise"] == revision["revised_premise"]
        assert len(imported_payload["revisions"]) == 1
        assert len(imported_payload["volume_goals"]) == 2
        assert all(goal["volume_id"] and goal["volume_title"] for goal in imported_payload["volume_goals"])
        assert imported_payload["stats"]["confirmed_goal_count"] == 2

        assert len(calls) >= 3

    print("INSPIRATION_FLOW_OK")


if __name__ == "__main__":
    main()