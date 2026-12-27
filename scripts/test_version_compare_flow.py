"""章节版本对比：逐段/行内差异、统计、反向与异常分支冒烟测试。"""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_DB = Path(tempfile.gettempdir()) / "doubao_writing_version_compare_smoke.db"
if _DB.exists():
    _DB.unlink()
for suffix in ("-wal", "-shm"):
    sidecar = Path(str(_DB) + suffix)
    if sidecar.exists():
        sidecar.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Chapter, ChapterVersion  # noqa: E402


def reconstruct(blocks: list[dict], side: str) -> str:
    """把差异块还原为某一侧正文，验证 diff 没有丢字或乱序。"""
    lines: list[str] = []
    for block in blocks:
        if block["type"] == "replace":
            segments = block["old_segments"] if side == "left" else block["new_segments"]
            lines.append("".join(segment["text"] for segment in segments))
        elif block["type"] == "equal":
            lines.extend(block["lines"])
        elif block["type"] == "delete" and side == "left":
            lines.extend(block["lines"])
        elif block["type"] == "insert" and side == "right":
            lines.extend(block["lines"])
    return "\n".join(lines)


def main() -> None:
    with TestClient(app) as client:
        created = client.post(
            "/api/projects",
            json={"title": "版本对比测试", "genre": "悬疑", "logline": "灯塔与旧信。"},
        )
        assert created.status_code == 201, created.text
        pid = created.json()["id"]

        with Session(engine) as session:
            chapter = Chapter(
                project_id=pid,
                chapter_no=1,
                title="雨夜来客",
                word_count=0,
                status="planned",
            )
            other_chapter = Chapter(
                project_id=pid,
                chapter_no=2,
                title="另一章",
                word_count=0,
                status="planned",
            )
            session.add(chapter)
            session.add(other_chapter)
            session.commit()
            session.refresh(chapter)
            session.refresh(other_chapter)
            chapter_id = chapter.id
            other_chapter_id = other_chapter.id

        def save(chapter: str, content: str, label: str | None = None) -> dict:
            payload: dict = {"content_md": content}
            if label:
                payload["label"] = label
            response = client.put(f"/api/chapters/{chapter}/content", json=payload)
            assert response.status_code == 200, response.text
            return response.json()

        v1 = save(chapter_id, "雨落在青石板上。\n\n周砚推开门。\n\n屋里很安静。", "初稿")
        v2 = save(
            chapter_id,
            "夜雨落在青石板上。\n\n周砚慢慢推开门。\n\n屋里静得能听见雨声。\n\n桌上多了一盏灯。",
            "二稿",
        )
        v3 = save(chapter_id, "夜雨落在青石板上。\n\n周砚推开门。\n\n屋里很安静。\n\n桌上多了一盏灯。", "三稿")
        same_a = save(chapter_id, "同一段。\n\n第二段。", "相同 A")
        same_b = save(chapter_id, "同一段。\n\n第二段。", "相同 B")
        other_v1 = save(other_chapter_id, "另一章正文。", "他章版本")

        def compare(left: str, right: str, chapter: str = chapter_id):
            return client.get(
                f"/api/chapters/{chapter}/versions/compare",
                params={"left_version_id": left, "right_version_id": right},
            )

        response = compare(v1["id"], v2["id"])
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["chapter_id"] == chapter_id
        assert data["left"]["version_no"] == 1 and data["left"]["label"] == "初稿"
        assert data["right"]["version_no"] == 2 and data["right"]["label"] == "二稿"
        assert data["left"]["kind"] == "manual_save"
        assert data["left"]["word_count"] == len("雨落在青石板上。周砚推开门。屋里很安静。")
        assert data["right"]["word_count"] == len(
            "夜雨落在青石板上。周砚慢慢推开门。屋里静得能听见雨声。桌上多了一盏灯。"
        )
        assert data["left"]["char_count"] == len(v1["content_md"])
        assert data["right"]["char_count"] == len(v2["content_md"])

        stats = data["stats"]
        assert stats["has_changes"] is True
        assert stats["added_chars"] > 0 and stats["removed_chars"] > 0
        assert stats["unchanged_chars"] > 0
        assert 0 < stats["similarity"] < 100
        assert stats["changed_blocks"] == sum(
            1 for block in data["blocks"] if block["type"] != "equal"
        )
        block_types = {block["type"] for block in data["blocks"]}
        assert {"equal", "replace", "insert"}.issubset(block_types), block_types

        # diff 必须无损还原左右两版正文
        assert reconstruct(data["blocks"], "left") == v1["content_md"]
        assert reconstruct(data["blocks"], "right") == v2["content_md"]

        # 行内高亮：修改句中保留相同片段，只标记改动片段
        replace_blocks = [block for block in data["blocks"] if block["type"] == "replace"]
        assert len(replace_blocks) == 3, replace_blocks
        # 第三段同时包含删字和加字
        third_old = replace_blocks[2]["old_segments"]
        third_new = replace_blocks[2]["new_segments"]
        assert any(segment["op"] == "delete" for segment in third_old)
        assert any(segment["op"] == "insert" for segment in third_new)
        first_old = replace_blocks[0]["old_segments"]
        first_new = replace_blocks[0]["new_segments"]
        assert first_old == [{"op": "equal", "text": "雨落在青石板上。"}]
        assert any(segment["op"] == "insert" for segment in first_new)
        assert "".join(segment["text"] for segment in first_old) == "雨落在青石板上。"
        assert "".join(segment["text"] for segment in first_new) == "夜雨落在青石板上。"
        # 改动应只落在一两个片段上，而不是整段全红全绿
        assert sum(1 for segment in first_new if segment["op"] == "insert") == 1
        assert not any(
            segment["op"] in {"delete", "insert"}
            for block in data["blocks"]
            if block["type"] == "equal"
            for segment in block.get("old_segments", [])
        )

        # 左右互换：新增/删除数字对调，左右版本信息对调
        reversed_response = compare(v2["id"], v1["id"])
        assert reversed_response.status_code == 200
        reversed_data = reversed_response.json()
        assert reversed_data["left"]["version_no"] == 2
        assert reversed_data["right"]["version_no"] == 1
        assert reversed_data["stats"]["added_chars"] == stats["removed_chars"]
        assert reversed_data["stats"]["removed_chars"] == stats["added_chars"]
        assert reconstruct(reversed_data["blocks"], "left") == v2["content_md"]
        assert reconstruct(reversed_data["blocks"], "right") == v1["content_md"]

        # 同一版本对比：无差异，相似度 100
        same_response = compare(v2["id"], v2["id"])
        assert same_response.status_code == 200
        same_data = same_response.json()
        assert same_data["stats"]["has_changes"] is False
        assert same_data["stats"]["added_chars"] == 0
        assert same_data["stats"]["removed_chars"] == 0
        assert same_data["stats"]["similarity"] == 100.0
        assert same_data["stats"]["changed_blocks"] == 0
        assert all(block["type"] == "equal" for block in same_data["blocks"])

        # 内容相同但版本号不同：同样应判定无差异
        equal_response = compare(same_a["id"], same_b["id"])
        assert equal_response.status_code == 200
        equal_data = equal_response.json()
        assert equal_data["stats"]["has_changes"] is False
        assert equal_data["stats"]["similarity"] == 100.0

        # 单行整段改写走行内字符级对比
        v4 = save(chapter_id, "他走进屋，看见桌上有一封旧信。", "单行 A")
        v5 = save(chapter_id, "他慢慢走进屋，看见桌上有一封泛黄旧信。", "单行 B")
        single = compare(v4["id"], v5["id"])
        assert single.status_code == 200, single.text
        single_data = single.json()
        assert len(single_data["blocks"]) == 1
        single_block = single_data["blocks"][0]
        assert single_block["type"] == "replace"
        assert "".join(seg["text"] for seg in single_block["old_segments"]) == "他走进屋，看见桌上有一封旧信。"
        assert "".join(seg["text"] for seg in single_block["new_segments"]) == "他慢慢走进屋，看见桌上有一封泛黄旧信。"
        inserted = "".join(seg["text"] for seg in single_block["new_segments"] if seg["op"] == "insert")
        assert inserted == "慢慢泛黄"
        assert reconstruct(single_data["blocks"], "left") == "他走进屋，看见桌上有一封旧信。"
        assert reconstruct(single_data["blocks"], "right") == "他慢慢走进屋，看见桌上有一封泛黄旧信。"

        # 空正文与有正文对比
        empty = save(chapter_id, "", "空稿")
        empty_response = compare(empty["id"], v5["id"])
        assert empty_response.status_code == 200, empty_response.text
        empty_data = empty_response.json()
        assert empty_data["stats"]["added_chars"] == len("他慢慢走进屋，看见桌上有一封泛黄旧信。")
        assert empty_data["stats"]["removed_chars"] == 0
        assert empty_data["stats"]["similarity"] == 0.0
        assert empty_data["blocks"][0]["type"] == "insert"
        assert reconstruct(empty_data["blocks"], "right") == "他慢慢走进屋，看见桌上有一封泛黄旧信。"

        # 删除段落（delete 块）：左边多两段，右边少两段
        v6 = save(chapter_id, "第一段。\n\n第二段。\n\n第三段。\n\n第四段。", "多段")
        v7 = save(chapter_id, "第一段。", "删段")
        deleted = compare(v6["id"], v7["id"])
        assert deleted.status_code == 200
        deleted_data = deleted.json()
        assert any(block["type"] == "delete" for block in deleted_data["blocks"])
        assert reconstruct(deleted_data["blocks"], "left") == v6["content_md"]
        assert reconstruct(deleted_data["blocks"], "right") == v7["content_md"]

        # 既有版本预览/列表接口不受 compare 路由影响
        fetched = client.get(f"/api/chapters/{chapter_id}/versions/{v1['id']}")
        assert fetched.status_code == 200 and fetched.json()["content_md"] == v1["content_md"]
        version_list = client.get(f"/api/chapters/{chapter_id}/versions")
        assert version_list.status_code == 200
        content_versions = [
            item for item in version_list.json() if item["kind"] == "manual_save"
        ]
        assert [item["version_no"] for item in content_versions][:3] == [10, 9, 8]

        # 追加一个蓝图版本用于验证非正文版本不可对比
        with Session(engine) as session:
            blueprint_version = ChapterVersion(
                chapter_id=chapter_id,
                version_no=99,
                kind="blueprint",
                label="章节蓝图",
                content_md=None,
                structured_json="{}",
                content_hash=hashlib.sha256(b"blueprint").hexdigest(),
                source="ai",
            )
            session.add(blueprint_version)
            session.commit()
            session.refresh(blueprint_version)
            blueprint_version_id = blueprint_version.id

        # 异常分支：蓝图版本 400、他章/不存在版本 404、章节不存在 404、缺少参数 422
        blueprint_resp = compare(blueprint_version_id, v1["id"])
        assert blueprint_resp.status_code == 400, blueprint_resp.text
        assert "不是正文版本" in blueprint_resp.json()["detail"]
        cross_chapter_resp = compare(other_v1["id"], v1["id"])
        assert cross_chapter_resp.status_code == 404, cross_chapter_resp.text
        missing_resp = compare("missing-version", v1["id"])
        assert missing_resp.status_code == 404, missing_resp.text
        missing_chapter_resp = compare(v1["id"], v2["id"], chapter="missing-chapter")
        assert missing_chapter_resp.status_code == 404, missing_chapter_resp.text
        missing_query = client.get(
            f"/api/chapters/{chapter_id}/versions/compare",
            params={"left_version_id": v1["id"]},
        )
        assert missing_query.status_code == 422

    print("VERSION_COMPARE_FLOW_OK")


if __name__ == "__main__":
    main()