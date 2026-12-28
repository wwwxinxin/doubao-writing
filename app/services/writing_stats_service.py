from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlmodel import Session, select

from app.models import Chapter, ChapterVersion, WritingGoal, utcnow
from app.services.draft_service import count_words
from app.services.review_service import CONTENT_VERSION_KINDS

DEFAULT_DAILY_WORD_GOAL = 2000
MIN_DAILY_WORD_GOAL = 100
MAX_DAILY_WORD_GOAL = 100000
DEFAULT_STATS_DAYS = 30
MIN_STATS_DAYS = 7
MAX_STATS_DAYS = 90

WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def count_version_words(text: str | None) -> int:
    """与章节保存 / 版本对比 / AI 生成统计保持同一字数口径。"""
    return count_words(text or "")


def as_local_date(value: datetime | None) -> date | None:
    """把数据库中的时间转换到本机时区对应日期，避免 UTC 跨日误分组。"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone().date()


def local_today() -> date:
    return datetime.now().astimezone().date()


def get_writing_goal(session: Session, project_id: str) -> WritingGoal | None:
    return session.exec(
        select(WritingGoal).where(WritingGoal.project_id == project_id)
    ).first()


def get_daily_word_goal(session: Session, project_id: str) -> tuple[int, bool]:
    goal = get_writing_goal(session, project_id)
    if goal is not None and MIN_DAILY_WORD_GOAL <= int(goal.daily_word_goal) <= MAX_DAILY_WORD_GOAL:
        return int(goal.daily_word_goal), True
    return DEFAULT_DAILY_WORD_GOAL, False


def set_daily_word_goal(session: Session, project_id: str, daily_word_goal: int) -> WritingGoal:
    if not MIN_DAILY_WORD_GOAL <= int(daily_word_goal) <= MAX_DAILY_WORD_GOAL:
        raise ValueError(
            f"每日目标需在 {MIN_DAILY_WORD_GOAL} 到 {MAX_DAILY_WORD_GOAL} 字之间"
        )
    now = utcnow()
    goal = get_writing_goal(session, project_id)
    if goal is None:
        goal = WritingGoal(
            project_id=project_id,
            daily_word_goal=int(daily_word_goal),
            created_at=now,
            updated_at=now,
        )
        session.add(goal)
    else:
        goal.daily_word_goal = int(daily_word_goal)
        goal.updated_at = now
        session.add(goal)
    session.commit()
    session.refresh(goal)
    return goal


def _collect_daily_activity(session: Session, project_id: str) -> dict[date, dict]:
    """按天汇总正文版本相对上一版的字数增量。

    - 每个章节按 version_no 升序比较相邻内容版本，只有新增出来的字数计入当天；
      删减不计负，避免修复或回滚把当日产出冲掉。
    - 稿件导入版本只作为后续版本的比较基线，不把导入的整本字数算成当天码字。
    - 返回 {local_date: {"words": int, "versions": int, "chapter_ids": set[str]}}。
    """
    chapter_ids = list(
        session.exec(select(Chapter.id).where(Chapter.project_id == project_id)).all()
    )
    if not chapter_ids:
        return {}

    versions = session.exec(
        select(ChapterVersion)
        .where(
            ChapterVersion.chapter_id.in_(chapter_ids),
            ChapterVersion.kind.in_(CONTENT_VERSION_KINDS),
        )
        .order_by(
            ChapterVersion.chapter_id.asc(),
            ChapterVersion.version_no.asc(),
            ChapterVersion.created_at.asc(),
        )
    ).all()

    activities: dict[date, dict] = {}
    previous_words: dict[str, int] = {}
    for version in versions:
        words = count_version_words(version.content_md)
        previous = previous_words.get(version.chapter_id, 0)
        delta = max(0, words - previous)
        previous_words[version.chapter_id] = words

        if version.source == "import":
            continue
        day = as_local_date(version.created_at)
        if day is None:
            continue
        bucket = activities.setdefault(
            day,
            {"words": 0, "versions": 0, "chapter_ids": set()},
        )
        bucket["words"] += delta
        bucket["versions"] += 1
        bucket["chapter_ids"].add(version.chapter_id)
    return activities


def _count_streak(activities: dict[date, dict], today: date, predicate) -> int:
    """连续满足条件的天数；当天尚未满足时从昨天往前算，避免上午就清零。"""
    cursor = today
    bucket = activities.get(cursor)
    if bucket is None or not predicate(bucket):
        cursor -= timedelta(days=1)
    count = 0
    while True:
        bucket = activities.get(cursor)
        if bucket is None or not predicate(bucket):
            break
        count += 1
        cursor -= timedelta(days=1)
    return count


def _build_summary(
    project_id: str,
    activities: dict[date, dict],
    today: date,
    daily_word_goal: int,
    goal_customized: bool,
) -> dict:
    today_bucket = activities.get(today)
    today_words = int(today_bucket["words"]) if today_bucket else 0
    today_versions = int(today_bucket["versions"]) if today_bucket else 0
    today_chapters = len(today_bucket["chapter_ids"]) if today_bucket else 0
    goal_met_today = today_words >= daily_word_goal
    remaining_today = max(daily_word_goal - today_words, 0)
    progress_percent = (
        min(100, int(round(today_words * 100 / daily_word_goal)))
        if daily_word_goal > 0
        else 0
    )
    streak_days = _count_streak(
        activities,
        today,
        lambda bucket: int(bucket["words"]) >= daily_word_goal,
    )
    writing_streak_days = _count_streak(
        activities,
        today,
        lambda bucket: int(bucket["words"]) > 0,
    )
    return {
        "project_id": project_id,
        "today": today.isoformat(),
        "daily_word_goal": daily_word_goal,
        "goal_customized": goal_customized,
        "today_words": today_words,
        "today_versions": today_versions,
        "today_chapters": today_chapters,
        "goal_met_today": goal_met_today,
        "remaining_today": remaining_today,
        "progress_percent": progress_percent,
        "streak_days": streak_days,
        "streak_includes_today": goal_met_today,
        "writing_streak_days": writing_streak_days,
    }


def build_writing_summary(
    session: Session,
    project_id: str,
    today: date | None = None,
) -> dict:
    """供项目总览复用的今日码字 / 连续达标摘要。"""
    target_day = today or local_today()
    daily_word_goal, goal_customized = get_daily_word_goal(session, project_id)
    activities = _collect_daily_activity(session, project_id)
    return _build_summary(
        project_id,
        activities,
        target_day,
        daily_word_goal,
        goal_customized,
    )


def build_writing_stats(
    session: Session,
    project_id: str,
    days: int = DEFAULT_STATS_DAYS,
    today: date | None = None,
) -> dict:
    if not MIN_STATS_DAYS <= int(days) <= MAX_STATS_DAYS:
        raise ValueError(f"统计天数需在 {MIN_STATS_DAYS} 到 {MAX_STATS_DAYS} 天之间")
    days = int(days)
    target_day = today or local_today()
    start_day = target_day - timedelta(days=days - 1)
    daily_word_goal, goal_customized = get_daily_word_goal(session, project_id)
    activities = _collect_daily_activity(session, project_id)
    summary = _build_summary(
        project_id,
        activities,
        target_day,
        daily_word_goal,
        goal_customized,
    )

    day_items: list[dict] = []
    range_total_words = 0
    range_active_days = 0
    range_met_days = 0
    range_versions = 0
    range_chapter_ids: set[str] = set()
    for offset in range(days):
        current_day = start_day + timedelta(days=offset)
        bucket = activities.get(current_day)
        words = int(bucket["words"]) if bucket else 0
        versions = int(bucket["versions"]) if bucket else 0
        chapter_ids = set(bucket["chapter_ids"]) if bucket else set()
        goal_met = words >= daily_word_goal
        range_total_words += words
        range_versions += versions
        range_chapter_ids.update(chapter_ids)
        if words > 0:
            range_active_days += 1
        if goal_met and words > 0:
            range_met_days += 1
        day_items.append(
            {
                "date": current_day.isoformat(),
                "weekday": WEEKDAY_LABELS[current_day.weekday()],
                "words": words,
                "versions": versions,
                "chapters": len(chapter_ids),
                "goal_met": goal_met and words > 0,
                "is_today": current_day == target_day,
            }
        )

    return {
        **summary,
        "range_days": days,
        "range_start": start_day.isoformat(),
        "range_end": target_day.isoformat(),
        "range_total_words": range_total_words,
        "range_average_words": int(round(range_total_words / days)),
        "range_active_days": range_active_days,
        "range_met_days": range_met_days,
        "range_versions": range_versions,
        "range_chapters": len(range_chapter_ids),
        "days": day_items,
    }