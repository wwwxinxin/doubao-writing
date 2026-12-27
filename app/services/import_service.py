from __future__ import annotations

from typing import Any

from sqlmodel import Session

from app.models import (
    Chapter,
    ChapterReview,
    ChapterVersion,
    CharacterStateEvent,
    ConsistencyDismissal,
    FactEvent,
    InspirationProfile,
    InspirationRevision,
    Job,
    JobEvent,
    MaterialItem,
    ModelTrace,
    Outline,
    Project,
    ReverseAnalysisReport,
    SettingEntry,
    SettingRelationship,
    SubmissionProfile,
    Volume,
    VolumeGoal,
    WritingGoal,
    new_id,
)
from app.services.export_service import EXPORT_FORMAT, EXPORT_VERSION


class BackupImportError(ValueError):
    """备份文件格式或内容不合法。"""


def _rows(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    rows = payload.get(key, [])
    if rows is None:
        return []
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise BackupImportError(f"备份字段 {key} 必须是对象数组")
    return rows


def _instantiate(model: type, row: dict[str, Any], overrides: dict[str, Any]):
    allowed = set(model.model_fields.keys())
    data = {key: value for key, value in row.items() if key in allowed}
    data.update(overrides)
    return model.model_validate(data)


def import_full_export(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise BackupImportError("备份内容必须是 JSON 对象")
    if payload.get("export_format") != EXPORT_FORMAT:
        raise BackupImportError("不是豆包写作完整备份文件")

    try:
        version = int(payload.get("export_version", 0))
    except (TypeError, ValueError) as exc:
        raise BackupImportError("备份版本号无效") from exc
    if version > EXPORT_VERSION:
        raise BackupImportError(f"备份版本 v{version} 高于当前支持的 v{EXPORT_VERSION}")

    project_row = payload.get("project")
    if not isinstance(project_row, dict) or not project_row.get("id"):
        raise BackupImportError("备份缺少 project 信息")

    volume_rows = _rows(payload, "volumes")
    setting_entry_rows = _rows(payload, "setting_entries")
    setting_relationship_rows = _rows(payload, "setting_relationships")
    character_state_rows = _rows(payload, "character_states")
    consistency_dismissal_rows = _rows(payload, "consistency_dismissals")
    writing_goal_rows = _rows(payload, "writing_goals")
    inspiration_profile_rows = _rows(payload, "inspiration_profiles")
    inspiration_revision_rows = _rows(payload, "inspiration_revisions")
    volume_goal_rows = _rows(payload, "volume_goals")
    material_item_rows = _rows(payload, "material_items")
    submission_profile_rows = _rows(payload, "submission_profiles")
    outline_rows = _rows(payload, "outlines")
    chapter_rows = _rows(payload, "chapters")
    version_rows = _rows(payload, "chapter_versions")
    review_rows = _rows(payload, "chapter_reviews")
    fact_rows = _rows(payload, "fact_events")
    job_rows = _rows(payload, "jobs")
    job_event_rows = _rows(payload, "job_events")
    trace_rows = _rows(payload, "model_traces")
    reverse_report_rows = _rows(payload, "reverse_analysis_reports")

    old_project_id = str(project_row["id"])
    new_project_id = new_id()

    chapter_map = {str(row["id"]): new_id() for row in chapter_rows if row.get("id")}
    volume_map = {str(row["id"]): new_id() for row in volume_rows if row.get("id")}
    setting_entry_map = {
        str(row["id"]): new_id() for row in setting_entry_rows if row.get("id")
    }
    version_map = {str(row["id"]): new_id() for row in version_rows if row.get("id")}
    job_map = {str(row["id"]): new_id() for row in job_rows if row.get("id")}

    project_title = str(project_row.get("title") or "未命名小说")
    if "导入副本" not in project_title:
        project_title = f"{project_title}（导入副本）"

    objects: list[Any] = []

    project = _instantiate(
        Project,
        project_row,
        {"id": new_project_id, "title": project_title, "user_id": "local"},
    )
    objects.append(project)

    for row in volume_rows:
        objects.append(
            _instantiate(
                Volume,
                row,
                {
                    "id": volume_map.get(str(row.get("id")), new_id()),
                    "project_id": new_project_id,
                },
            )
        )

    for row in setting_entry_rows:
        objects.append(
            _instantiate(
                SettingEntry,
                row,
                {
                    "id": setting_entry_map.get(str(row.get("id")), new_id()),
                    "project_id": new_project_id,
                },
            )
        )

    for row in setting_relationship_rows:
        old_source_id = row.get("source_id")
        old_target_id = row.get("target_id")
        new_source_id = setting_entry_map.get(str(old_source_id)) if old_source_id else None
        new_target_id = setting_entry_map.get(str(old_target_id)) if old_target_id else None
        if not new_source_id or not new_target_id:
            continue
        objects.append(
            _instantiate(
                SettingRelationship,
                row,
                {
                    "id": new_id(),
                    "project_id": new_project_id,
                    "source_id": new_source_id,
                    "target_id": new_target_id,
                },
            )
        )

    for row in character_state_rows:
        old_entry_id = row.get("entry_id")
        old_chapter_id = row.get("chapter_id")
        new_entry_id = setting_entry_map.get(str(old_entry_id)) if old_entry_id else None
        if not new_entry_id:
            continue
        objects.append(
            _instantiate(
                CharacterStateEvent,
                row,
                {
                    "id": new_id(),
                    "project_id": new_project_id,
                    "entry_id": new_entry_id,
                    "chapter_id": (
                        chapter_map.get(str(old_chapter_id))
                        if old_chapter_id and str(old_chapter_id) in chapter_map
                        else None
                    ),
                },
            )
        )

    for row in consistency_dismissal_rows:
        if not str(row.get("issue_key") or "").strip():
            continue
        objects.append(
            _instantiate(
                ConsistencyDismissal,
                row,
                {"id": new_id(), "project_id": new_project_id},
            )
        )

    for row in writing_goal_rows[:1]:
        try:
            goal_value = int(row.get("daily_word_goal"))
        except (TypeError, ValueError):
            continue
        if not 100 <= goal_value <= 100000:
            continue
        objects.append(
            _instantiate(
                WritingGoal,
                row,
                {
                    "id": new_id(),
                    "project_id": new_project_id,
                    "daily_word_goal": goal_value,
                },
            )
        )

    imported_profile_count = 0
    for row in inspiration_profile_rows[:1]:
        objects.append(
            _instantiate(
                InspirationProfile,
                row,
                {"id": new_id(), "project_id": new_project_id},
            )
        )
        imported_profile_count = 1

    imported_revision_count = 0
    for row in inspiration_revision_rows:
        objects.append(
            _instantiate(
                InspirationRevision,
                row,
                {"id": new_id(), "project_id": new_project_id},
            )
        )
        imported_revision_count += 1

    imported_volume_goal_count = 0
    seen_volume_ids: set[str] = set()
    for row in volume_goal_rows:
        old_volume_id = row.get("volume_id")
        new_volume_id = (
            volume_map.get(str(old_volume_id))
            if old_volume_id and str(old_volume_id) in volume_map
            else None
        )
        if new_volume_id:
            if new_volume_id in seen_volume_ids:
                continue
            seen_volume_ids.add(new_volume_id)
        objects.append(
            _instantiate(
                VolumeGoal,
                row,
                {
                    "id": new_id(),
                    "project_id": new_project_id,
                    "volume_id": new_volume_id,
                },
            )
        )
        imported_volume_goal_count += 1

    imported_material_count = 0
    active_material_stages: set[str] = set()
    for row in material_item_rows:
        kind = str(row.get("kind") or "template")
        stage = str(row.get("stage") or ("sample" if kind == "sample" else "draft"))
        if kind == "sample":
            stage = "sample"
        if stage == "sample" and kind != "sample":
            stage = "draft"
        is_active = bool(row.get("is_active")) and stage not in active_material_stages
        if is_active:
            active_material_stages.add(stage)
        content = str(row.get("content") or "").strip()
        title = str(row.get("title") or "").strip()
        if not content or not title:
            continue
        objects.append(
            _instantiate(
                MaterialItem,
                row,
                {
                    "id": new_id(),
                    "project_id": new_project_id,
                    "kind": kind,
                    "stage": stage,
                    "title": title[:160],
                    "content": content[:30000],
                    "is_active": is_active,
                },
            )
        )
        imported_material_count += 1

    imported_submission_count = 0
    for row in submission_profile_rows[:1]:
        objects.append(
            _instantiate(
                SubmissionProfile,
                row,
                {"id": new_id(), "project_id": new_project_id},
            )
        )
        imported_submission_count = 1

    for row in outline_rows:
        objects.append(
            _instantiate(
                Outline,
                row,
                {"id": new_id(), "project_id": new_project_id},
            )
        )

    for row in chapter_rows:
        old_current_version_id = row.get("current_version_id")
        old_volume_id = row.get("volume_id")
        objects.append(
            _instantiate(
                Chapter,
                row,
                {
                    "id": chapter_map.get(str(row.get("id")), new_id()),
                    "project_id": new_project_id,
                    "volume_id": (
                        volume_map.get(str(old_volume_id))
                        if old_volume_id and str(old_volume_id) in volume_map
                        else None
                    ),
                    "current_version_id": (
                        version_map.get(str(old_current_version_id))
                        if old_current_version_id
                        else None
                    ),
                },
            )
        )

    for row in version_rows:
        old_parent_id = row.get("parent_version_id")
        old_chapter_id = row.get("chapter_id")
        objects.append(
            _instantiate(
                ChapterVersion,
                row,
                {
                    "id": version_map.get(str(row.get("id")), new_id()),
                    "chapter_id": chapter_map.get(str(old_chapter_id), new_id()),
                    "parent_version_id": (
                        version_map.get(str(old_parent_id)) if old_parent_id else None
                    ),
                },
            )
        )

    for row in review_rows:
        old_chapter_id = row.get("chapter_id")
        old_draft_version_id = row.get("draft_version_id")
        old_fix_version_id = row.get("fix_version_id")
        objects.append(
            _instantiate(
                ChapterReview,
                row,
                {
                    "id": new_id(),
                    "project_id": new_project_id,
                    "chapter_id": chapter_map.get(str(old_chapter_id), new_id()),
                    "draft_version_id": (
                        version_map.get(str(old_draft_version_id))
                        if old_draft_version_id
                        else None
                    ),
                    "fix_version_id": (
                        version_map.get(str(old_fix_version_id))
                        if old_fix_version_id
                        else None
                    ),
                },
            )
        )

    for row in fact_rows:
        old_chapter_id = row.get("chapter_id")
        old_version_id = row.get("chapter_version_id")
        objects.append(
            _instantiate(
                FactEvent,
                row,
                {
                    "id": new_id(),
                    "project_id": new_project_id,
                    "chapter_id": (
                        chapter_map.get(str(old_chapter_id)) if old_chapter_id else None
                    ),
                    "chapter_version_id": (
                        version_map.get(str(old_version_id)) if old_version_id else None
                    ),
                },
            )
        )

    for row in job_rows:
        old_chapter_id = row.get("chapter_id")
        status = str(row.get("status") or "unknown")
        overrides: dict[str, Any] = {
            "id": job_map.get(str(row.get("id")), new_id()),
            "project_id": new_project_id,
            "chapter_id": (
                chapter_map.get(str(old_chapter_id)) if old_chapter_id else None
            ),
            # 幂等键属于原任务实例；副本中保留可能导致重复导入时唯一键冲突。
            "idempotency_key": None,
            "lease_owner": None,
            "lease_until": None,
        }
        if status in {"queued", "running"}:
            overrides["status"] = "cancelled"
            overrides["error_message"] = "备份导入不会恢复后台执行；如仍需生成，请在界面中重新发起或重试。"
        objects.append(_instantiate(Job, row, overrides))

    for row in job_event_rows:
        old_job_id = str(row.get("job_id") or "")
        new_job_id = job_map.get(old_job_id)
        if not new_job_id:
            continue
        objects.append(
            _instantiate(
                JobEvent,
                row,
                {
                    "id": new_id(),
                    "project_id": new_project_id,
                    "job_id": new_job_id,
                },
            )
        )

    for row in trace_rows:
        old_chapter_id = row.get("chapter_id")
        old_job_id = row.get("job_id")
        objects.append(
            _instantiate(
                ModelTrace,
                row,
                {
                    "id": new_id(),
                    "project_id": new_project_id,
                    "chapter_id": (
                        chapter_map.get(str(old_chapter_id)) if old_chapter_id else None
                    ),
                    "job_id": job_map.get(str(old_job_id)) if old_job_id else None,
                },
            )
        )

    for row in reverse_report_rows:
        objects.append(
            _instantiate(
                ReverseAnalysisReport,
                row,
                {"id": new_id(), "project_id": new_project_id},
            )
        )

    try:
        session.add_all(objects)
        session.commit()
        session.refresh(project)
    except Exception as exc:  # noqa: BLE001 - 导入失败需要回滚并转成可展示错误
        session.rollback()
        raise BackupImportError(f"写入数据库失败：{exc}") from exc

    return {
        "project": project,
        "counts": {
            "outlines": len(outline_rows),
            "chapters": len(chapter_rows),
            "chapter_versions": len(version_rows),
            "chapter_reviews": len(review_rows),
            "fact_events": len(fact_rows),
            "character_states": len(character_state_rows),
            "consistency_dismissals": len(consistency_dismissal_rows),
            "writing_goals": min(len(writing_goal_rows), 1),
            "inspiration_profiles": imported_profile_count,
            "inspiration_revisions": imported_revision_count,
            "volume_goals": imported_volume_goal_count,
            "material_items": imported_material_count,
            "submission_profiles": imported_submission_count,
            "jobs": len(job_rows),
            "job_events": len(job_event_rows),
            "model_traces": len(trace_rows),
            "reverse_analysis_reports": len(reverse_report_rows),
        },
    }
