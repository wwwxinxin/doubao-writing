from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlmodel import Session, select

from app.database import get_session
from app.models import Chapter, ChapterReview, FactEvent, Job, Project, Volume
from app.schemas import ProjectRead, VolumeCreate, VolumeRead, VolumeUpdate
from app.services.character_state_service import build_character_state_tracker
from app.services.consistency_service import build_consistency_tracker
from app.services.fact_service import build_continuity_overview
from app.services.setting_service import build_settings_stats
from app.services.rhythm_service import build_rhythm_stats, get_chapter_function_type, label_for
from app.services import (
    inspiration_service,
    materials_service,
    submission_service,
    writing_stats_service,
)

router = APIRouter()

MAX_VOLUMES_PER_PROJECT = 30


def _touch_project(session: Session, project: Project) -> None:
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)


def _require_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


def _require_volume(session: Session, volume_id: str) -> Volume:
    volume = session.get(Volume, volume_id)
    if volume is None:
        raise HTTPException(status_code=404, detail="分卷不存在")
    return volume


def _ordered_volumes(session: Session, project_id: str) -> list[Volume]:
    return list(
        session.exec(
            select(Volume)
            .where(Volume.project_id == project_id)
            .order_by(Volume.order_index.asc(), Volume.created_at.asc())
        ).all()
    )


def _latest_reviews(session: Session, project_id: str) -> dict[str, ChapterReview]:
    reviews = session.exec(
        select(ChapterReview)
        .where(ChapterReview.project_id == project_id)
        .order_by(ChapterReview.created_at.asc(), ChapterReview.round_no.asc())
    ).all()
    latest: dict[str, ChapterReview] = {}
    for review in reviews:
        latest[review.chapter_id] = review
    return latest


def _chapter_stage(chapter: Chapter, latest_review: ChapterReview | None) -> tuple[str, str]:
    word_count = int(chapter.word_count or 0)
    if word_count > 0:
        if latest_review is not None:
            if latest_review.passed:
                return "review_passed", "审稿通过"
            return "review_failed", "审稿未过"
        return "drafted", "已有正文"
    if chapter.blueprint_status == "approved":
        return "ready_for_draft", "蓝图已批"
    if chapter.blueprint_status == "generating":
        return "blueprint_generating", "蓝图生成中"
    if chapter.blueprint_status == "draft":
        return "blueprint_review", "蓝图待确认"
    return "planned", "待规划"


def _progress_percent(current: int, target: int | None) -> float:
    if not target or target <= 0:
        return 0.0
    return round(min(100.0, current / target * 100.0), 1)


def _summarize_group(
    group_id: str | None,
    title: str,
    summary: str | None,
    target_words: int | None,
    order_index: int | None,
    chapters: list[Chapter],
    default_chapter_target: int | None,
) -> dict:
    word_count = sum(int(chapter.word_count or 0) for chapter in chapters)
    effective_target = target_words
    if not effective_target:
        effective_target = sum(
            int(chapter.target_words or default_chapter_target or 0)
            for chapter in chapters
        )
    return {
        "id": group_id,
        "title": title,
        "summary": summary,
        "target_words": target_words,
        "effective_target_words": effective_target or None,
        "order_index": order_index,
        "chapter_count": len(chapters),
        "written_chapters": sum(1 for chapter in chapters if int(chapter.word_count or 0) > 0),
        "word_count": word_count,
        "progress_percent": _progress_percent(word_count, effective_target or None),
    }


@router.get("/projects/{project_id}/overview")
def get_project_overview(
    project_id: str,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    volumes = _ordered_volumes(session, project_id)
    chapters = list(
        session.exec(
            select(Chapter)
            .where(Chapter.project_id == project_id)
            .order_by(Chapter.chapter_no.asc())
        ).all()
    )
    latest_reviews = _latest_reviews(session, project_id)
    proposed_facts = list(
        session.exec(
            select(FactEvent)
            .where(
                FactEvent.project_id == project_id,
                FactEvent.status == "proposed",
            )
            .order_by(FactEvent.created_at.desc())
        ).all()
    )
    failed_jobs = list(
        session.exec(
            select(Job).where(
                Job.project_id == project_id,
                Job.status == "failed",
            )
        ).all()
    )
    continuity = build_continuity_overview(session, project_id)
    settings_stats = build_settings_stats(session, project_id)
    char_tracker = build_character_state_tracker(session, project_id)
    char_stats = char_tracker["stats"]
    settings_stats["character_states"] = char_stats
    rhythm_stats = build_rhythm_stats(session, project_id, chapters)
    consistency_tracker = build_consistency_tracker(session, project_id)
    consistency_stats = consistency_tracker["stats"]
    writing_summary = writing_stats_service.build_writing_summary(session, project_id)
    inspiration_summary = inspiration_service.build_overview_summary(session, project_id)
    materials_summary = materials_service.build_overview_summary(session, project_id)
    submission_summary = submission_service.build_overview_summary(session, project_id)
    covered_consistency_types = {
        ("character", "after_death"),
        ("character", "post_death_mention"),
        ("character", "after_exit"),
        ("foreshadow", "foreshadow_stale"),
    }
    extra_consistency_warnings = [
        issue
        for issue in consistency_tracker["issues"]
        if not issue["dismissed"]
        and issue["severity"] == "warning"
        and (issue["category"], issue["type"]) not in covered_consistency_types
    ]

    volume_ids = {volume.id for volume in volumes}
    chapters_by_volume: dict[str | None, list[Chapter]] = {volume.id: [] for volume in volumes}
    unassigned: list[Chapter] = []
    for chapter in chapters:
        if chapter.volume_id and chapter.volume_id in volume_ids:
            chapters_by_volume[chapter.volume_id].append(chapter)
        else:
            unassigned.append(chapter)

    chapter_items: list[dict] = []
    for chapter in chapters:
        latest = latest_reviews.get(chapter.id)
        stage, stage_label = _chapter_stage(chapter, latest)
        chapter_items.append(
            {
                "id": chapter.id,
                "chapter_no": chapter.chapter_no,
                "title": chapter.title or "未命名",
                "volume_id": chapter.volume_id if chapter.volume_id in volume_ids else None,
                "status": chapter.status,
                "stage": stage,
                "stage_label": stage_label,
                "word_count": int(chapter.word_count or 0),
                "target_words": chapter.target_words or project.chapter_target_words,
                "blueprint_status": chapter.blueprint_status,
                "function_type": get_chapter_function_type(chapter),
                "function_label": label_for(get_chapter_function_type(chapter)),
                "locked": chapter.locked,
                "updated_at": chapter.updated_at.isoformat() if chapter.updated_at else None,
                "latest_review": (
                    {
                        "id": latest.id,
                        "round_no": latest.round_no,
                        "score": latest.score,
                        "passed": latest.passed,
                        "summary": latest.summary,
                    }
                    if latest is not None
                    else None
                ),
            }
        )

    volume_items = [
        _summarize_group(
            volume.id,
            volume.title,
            volume.summary,
            volume.target_words,
            volume.order_index,
            chapters_by_volume.get(volume.id, []),
            project.chapter_target_words,
        )
        for volume in volumes
    ]
    unassigned_summary = _summarize_group(
        None,
        "未分卷",
        "尚未归入任何分卷的章节",
        None,
        999999,
        unassigned,
        project.chapter_target_words,
    )

    total_words = sum(int(chapter.word_count or 0) for chapter in chapters)
    target_words = project.target_words or sum(
        int(item["effective_target_words"] or 0) for item in volume_items
    ) or unassigned_summary["effective_target_words"] or None
    written_chapters = sum(1 for chapter in chapters if int(chapter.word_count or 0) > 0)
    reviewed_chapters = sum(1 for chapter in chapters if chapter.id in latest_reviews)
    passed_chapters = sum(
        1 for chapter in chapters if getattr(latest_reviews.get(chapter.id), "passed", False)
    )

    open_foreshadows = [
        item for item in continuity.get("foreshadows", []) if item.get("status") != "recovered"
    ]
    stale_foreshadows = [
        item for item in open_foreshadows if item.get("needs_reminder")
    ]
    chapter_by_no = {item["chapter_no"]: item for item in chapter_items}
    foreshadow_items = []
    for item in open_foreshadows[:8]:
        chapter_no = item.get("latest_chapter_no") or item.get("planted_chapter_no")
        matched_chapter = chapter_by_no.get(chapter_no) if chapter_no else None
        foreshadow_items.append(
            {
                "chapter_id": matched_chapter["id"] if matched_chapter else None,
                "chapter_no": chapter_no,
                "title": item.get("title") or "未命名伏笔",
                "detail": item.get("reminder_reason") or item.get("latest_content") or "尚未回收",
            }
        )
    failed_review_items = [
        {
            "chapter_id": item["id"],
            "chapter_no": item["chapter_no"],
            "title": item["title"],
            "detail": f"第 {item['latest_review']['round_no']} 轮 · {item['latest_review']['score']} 分",
        }
        for item in chapter_items
        if item["latest_review"] and not item["latest_review"]["passed"]
    ]
    blueprint_pending_items = [
        {
            "chapter_id": item["id"],
            "chapter_no": item["chapter_no"],
            "title": item["title"],
            "detail": "蓝图已生成，等待批准",
        }
        for item in chapter_items
        if item["blueprint_status"] == "draft"
    ]
    unwritten_items = [
        {
            "chapter_id": item["id"],
            "chapter_no": item["chapter_no"],
            "title": item["title"],
            "detail": item["stage_label"],
        }
        for item in chapter_items
        if item["word_count"] == 0
    ]
    fact_items = [
        {
            "fact_id": fact.id,
            "chapter_id": fact.chapter_id,
            "title": fact.entity_name or "未命名实体",
            "detail": fact.content[:120],
        }
        for fact in proposed_facts[:6]
    ]

    char_warning_items = [
        {
            "character_id": warning.get("character_id"),
            "chapter_id": warning.get("chapter_id"),
            "chapter_no": warning.get("chapter_no"),
            "title": warning.get("character_name") or "未命名角色",
            "detail": (warning.get("message") or "")[:140],
        }
        for warning in char_tracker["warnings"]
        if warning.get("severity") == "warning"
    ][:6]
    consistency_warning_items = [
        {
            "chapter_id": issue.get("chapter_id"),
            "chapter_no": issue.get("chapter_no"),
            "title": issue.get("title") or "一致性提醒",
            "detail": (issue.get("message") or "")[:140],
        }
        for issue in extra_consistency_warnings[:6]
    ]

    daily_goal_todos = []
    if chapters and not writing_summary["goal_met_today"]:
        daily_goal_todos.append(
            {
                "key": "daily_goal",
                "title": "今日字数目标未完成",
                "count": 1,
                "hint": (
                    f"今天已写 {writing_summary['today_words']} 字，目标 "
                    f"{writing_summary['daily_word_goal']} 字，还差 "
                    f"{writing_summary['remaining_today']} 字；点开写作统计看进度和趋势"
                ),
                "items": [],
            }
        )

    inspiration_todos = []
    if (
        not inspiration_summary["has_premise"]
        and inspiration_summary["volume_goal_count"] == 0
    ):
        inspiration_todos.append(
            {
                "key": "inspiration",
                "title": "故事概要与卷目标还没梳理",
                "count": 1,
                "hint": "先写下总概要，再用 AI 审改概要、推演各卷目标；AI 只给提案，确认后才写入",
                "items": [],
            }
        )

    materials_todos = []
    if chapters and materials_summary["total_count"] == 0:
        materials_todos.append(
            {
                "key": "materials",
                "title": "素材库还没有范文或风格模板",
                "count": 1,
                "hint": "保存认可的范文或润色模板，写作时点“选用”才会注入正文生成、修复和润色；不选用不会生效",
                "items": [],
            }
        )

    submission_todos = []
    if chapters and not submission_summary["has_outline"]:
        submission_todos.append(
            {
                "key": "submission",
                "title": "投稿资料与投稿大纲还没整理",
                "count": 1,
                "hint": "整理作品卖点与简介，可用 AI 生成投稿大纲；确认保存后复制或导出 TXT，提交前核对人物情节与正文一致",
                "items": [],
            }
        )

    todos = [
        *inspiration_todos,
        *materials_todos,
        *submission_todos,
        *daily_goal_todos,
        {
            "key": "foreshadows",
            "title": "未回收伏笔",
            "count": len(open_foreshadows),
            "hint": (
                f"尚有 {len(open_foreshadows)} 条伏笔未回收"
                + (f"，其中 {len(stale_foreshadows)} 条长期未推进，点开伏笔追踪处理" if stale_foreshadows else "，可点开伏笔追踪查看进度")
            ),
            "items": foreshadow_items,
        },
        *(
            [
                {
                    "key": "character_states",
                    "title": "角色状态待核对",
                    "count": char_stats["warning_count"],
                    "hint": f"有 {char_stats['warning_count']} 名角色的生死/在场状态存在疑点，点开角色状态逐条核对",
                    "items": char_warning_items,
                }
            ]
            if char_stats["warning_count"] > 0
            else []
        ),
        *(
            [
                {
                    "key": "consistency",
                    "title": "一致性问题待核对",
                    "count": len(extra_consistency_warnings),
                    "hint": f"角色设定、章节结构或事实账本有 {len(extra_consistency_warnings)} 条冲突/疑点，点开一致性检查逐条核对",
                    "items": consistency_warning_items,
                }
            ]
            if extra_consistency_warnings
            else []
        ),
        *(
            [
                {
                    "key": "rhythm",
                    "title": "章节节奏提醒",
                    "count": len(rhythm_stats["warnings"]),
                    "hint": "连续推进章或连续呼吸章容易显得机械，点开对应章节调整 blueprint.function_type",
                    "items": [
                        {
                            "chapter_id": warning["chapter_ids"][-1],
                            "chapter_no": warning["end_chapter_no"],
                            "title": warning["message"][:60],
                            "detail": warning["suggestion"],
                        }
                        for warning in rhythm_stats["warnings"][:6]
                    ],
                }
            ]
            if rhythm_stats["warnings"]
            else []
        ),
        {
            "key": "facts",
            "title": "待确认事实",
            "count": len(proposed_facts),
            "hint": "确认后会稳定注入后续章节上下文",
            "items": fact_items,
        },
        {
            "key": "review_failed",
            "title": "审稿未通过章节",
            "count": len(failed_review_items),
            "hint": "可以回到章节写作里继续修复",
            "items": failed_review_items[:8],
        },
        {
            "key": "blueprint_review",
            "title": "蓝图待确认",
            "count": len(blueprint_pending_items),
            "hint": "蓝图批准后才能生成正文",
            "items": blueprint_pending_items[:8],
        },
        {
            "key": "unwritten",
            "title": "待写章节",
            "count": len(unwritten_items),
            "hint": "按章节顺序推进，不必一次写完",
            "items": unwritten_items[:8],
        },
    ]
    if failed_jobs:
        todos.append(
            {
                "key": "failed_jobs",
                "title": "失败任务",
                "count": len(failed_jobs),
                "hint": "可打开任务记录查看原因或重试",
                "items": [],
            }
        )
    if settings_stats["entry_count"] == 0:
        todos.insert(
            0,
            {
                "key": "settings",
                "title": "设定资料库还没建立",
                "count": 1,
                "hint": "先录入主角、世界观和关键地点，写正文和审稿会自动引用",
                "items": [],
            },
        )
    if char_stats["character_count"] > 0 and char_stats["tracked_count"] == 0:
        todos.append(
            {
                "key": "character_states_setup",
                "title": "角色还没有随章状态记录",
                "count": 1,
                "hint": "记录关键章节的生死、退场和地点变化，生成蓝图和正文时会自动按章节生效",
                "items": [],
            }
        )

    next_chapter = None
    for item in chapter_items:
        if item["word_count"] == 0:
            next_chapter = item
            next_reason = "下一章尚未写正文"
            break
    else:
        next_chapter = next((item for item in chapter_items if item["stage"] == "review_failed"), None)
        next_reason = "有章节审稿未通过" if next_chapter else ""
    if next_chapter is None and chapter_items:
        next_chapter = chapter_items[0]
        next_reason = "回到第一章检查"
    if not chapter_items:
        next_reason = "还没有章节，先到结构页创建章节"

    return {
        "project": ProjectRead.model_validate(project).model_dump(mode="json"),
        "stats": {
            "target_words": target_words,
            "project_target_words": project.target_words,
            "chapter_target_words": project.chapter_target_words,
            "total_words": total_words,
            "progress_percent": _progress_percent(total_words, target_words),
            "chapter_count": len(chapters),
            "written_chapters": written_chapters,
            "reviewed_chapters": reviewed_chapters,
            "passed_chapters": passed_chapters,
            "volume_count": len(volumes),
            "locked_chapters": sum(1 for chapter in chapters if chapter.locked),
            "unassigned_chapters": len(unassigned),
        },
        "volumes": volume_items,
        "unassigned": unassigned_summary,
        "chapters": chapter_items,
        "todos": todos,
        "next_chapter": next_chapter,
        "next_reason": next_reason,
        "continuity": {
            "entity_count": continuity.get("entity_count", 0),
            "foreshadow_count": continuity.get("foreshadow_count", 0),
            "open_foreshadow_count": continuity.get("open_foreshadow_count", 0),
            "stale_foreshadow_count": continuity.get("stale_foreshadow_count", 0),
        },
        "settings": settings_stats,
        "character_states": char_stats,
        "consistency": {
            **consistency_stats,
            "extra_warning_count": len(extra_consistency_warnings),
        },
        "writing": writing_summary,
        "inspiration": inspiration_summary,
        "materials": materials_summary,
        "submission": submission_summary,
        "rhythm": rhythm_stats,
    }


@router.get("/projects/{project_id}/volumes", response_model=list[VolumeRead])
def list_volumes(project_id: str, session: Session = Depends(get_session)):
    _require_project(session, project_id)
    return _ordered_volumes(session, project_id)


@router.post("/projects/{project_id}/volumes", response_model=VolumeRead, status_code=201)
def create_volume(
    project_id: str,
    payload: VolumeCreate,
    session: Session = Depends(get_session),
):
    project = _require_project(session, project_id)
    existing = _ordered_volumes(session, project_id)
    if len(existing) >= MAX_VOLUMES_PER_PROJECT:
        raise HTTPException(status_code=400, detail=f"最多支持 {MAX_VOLUMES_PER_PROJECT} 个分卷")
    title = (payload.title or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail="分卷名称不能为空")
    order_index = payload.order_index
    if order_index is None:
        order_index = (max((volume.order_index for volume in existing), default=-1) + 1)
    volume = Volume(
        project_id=project_id,
        title=title,
        summary=(payload.summary or "").strip() or None,
        target_words=payload.target_words,
        order_index=order_index,
    )
    session.add(volume)
    _touch_project(session, project)
    session.commit()
    session.refresh(volume)
    return volume


@router.patch("/volumes/{volume_id}", response_model=VolumeRead)
def update_volume(
    volume_id: str,
    payload: VolumeUpdate,
    session: Session = Depends(get_session),
):
    volume = _require_volume(session, volume_id)
    project = _require_project(session, volume.project_id)
    provided = payload.model_fields_set
    if provided & {"title", "summary", "target_words", "order_index"}:
        if "title" in provided:
            title = (payload.title or "").strip()
            if not title:
                raise HTTPException(status_code=400, detail="分卷名称不能为空")
            volume.title = title
        if "summary" in provided:
            volume.summary = (payload.summary or "").strip() or None
        if "target_words" in provided:
            volume.target_words = payload.target_words
        if "order_index" in provided and payload.order_index is not None:
            volume.order_index = payload.order_index
        volume.updated_at = datetime.now(timezone.utc)
        session.add(volume)
        _touch_project(session, project)
        session.commit()
        session.refresh(volume)
    return volume


@router.delete("/volumes/{volume_id}", status_code=204)
def delete_volume(volume_id: str, session: Session = Depends(get_session)):
    volume = _require_volume(session, volume_id)
    project = session.get(Project, volume.project_id)
    chapters = session.exec(
        select(Chapter).where(Chapter.volume_id == volume_id)
    ).all()
    for chapter in chapters:
        chapter.volume_id = None
        chapter.updated_at = datetime.now(timezone.utc)
        session.add(chapter)
    session.delete(volume)
    if project is not None:
        _touch_project(session, project)
    session.commit()
    return Response(status_code=204)


@router.post("/volumes/{volume_id}/move", response_model=list[VolumeRead])
def move_volume(volume_id: str, direction: str = "up", session: Session = Depends(get_session)):
    volume = _require_volume(session, volume_id)
    if direction not in {"up", "down"}:
        raise HTTPException(status_code=422, detail="direction 只能是 up 或 down")
    volumes = _ordered_volumes(session, volume.project_id)
    ids = [item.id for item in volumes]
    index = ids.index(volume_id)
    target_index = index - 1 if direction == "up" else index + 1
    if target_index < 0 or target_index >= len(volumes):
        raise HTTPException(status_code=400, detail="已经到达分卷顺序边界")
    for position, item in enumerate(volumes):
        item.order_index = position
        session.add(item)
    first, second = volumes[index], volumes[target_index]
    first.order_index, second.order_index = second.order_index, first.order_index
    session.add(first)
    session.add(second)
    project = session.get(Project, volume.project_id)
    if project is not None:
        _touch_project(session, project)
    session.commit()
    return _ordered_volumes(session, volume.project_id)