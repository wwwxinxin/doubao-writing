from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from app.agents.inspiration_agent import (
    PREMISE_REVIEW_AGENT_NAME,
    PREMISE_REVIEW_PROMPT_VERSION,
    VOLUME_PLAN_AGENT_NAME,
    VOLUME_PLAN_PROMPT_VERSION,
    InspirationAgent,
    InspirationAgentError,
)
from app.llm.gateway import ModelNotConfiguredError, llm_gateway
from app.models import (
    Chapter,
    InspirationProfile,
    InspirationRevision,
    Outline,
    Project,
    SettingEntry,
    Volume,
    VolumeGoal,
    new_id,
    utcnow,
)
from app.services.trace_service import record_model_trace

REVISION_PAGE_SIZE = 8
ALLOWED_GOAL_STATUSES = {"draft", "confirmed"}
SETTING_CATEGORY_LABELS = {
    "character": "人物",
    "faction": "势力",
    "location": "地点",
    "item": "物品",
    "world": "世界观",
}


class InspirationError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def count_chars(text: str | None) -> int:
    return len(re.sub(r"\s+", "", text or ""))


def _strip_limit(value: str | None, limit: int) -> str:
    return (value or "").strip()[:limit]


def get_profile(session: Session, project_id: str) -> InspirationProfile | None:
    return session.exec(
        select(InspirationProfile).where(InspirationProfile.project_id == project_id)
    ).first()


def _profile_dict(
    profile: InspirationProfile | None, project_id: str
) -> dict[str, Any]:
    if profile is None:
        return {
            "project_id": project_id,
            "premise": "",
            "protagonist": "",
            "core_conflict": "",
            "desired_direction": "",
            "premise_chars": 0,
            "created_at": None,
            "updated_at": None,
        }
    return {
        "project_id": project_id,
        "premise": profile.premise or "",
        "protagonist": profile.protagonist or "",
        "core_conflict": profile.core_conflict or "",
        "desired_direction": profile.desired_direction or "",
        "premise_chars": count_chars(profile.premise),
        "created_at": profile.created_at,
        "updated_at": profile.updated_at,
    }


def _revision_dict(revision: InspirationRevision) -> dict[str, Any]:
    return {
        "id": revision.id,
        "project_id": revision.project_id,
        "kind": revision.kind,
        "instruction": revision.instruction,
        "input_premise": revision.input_premise,
        "review_md": revision.review_md,
        "revised_premise": revision.revised_premise,
        "model_name": revision.model_name,
        "prompt_version": revision.prompt_version,
        "adopted_at": revision.adopted_at,
        "created_at": revision.created_at,
    }


def _parse_proposal(profile: InspirationProfile | None) -> dict[str, Any] | None:
    if profile is None or not profile.volume_proposal_json:
        return None
    try:
        data = json.loads(profile.volume_proposal_json)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not data.get("items"):
        return None
    items: list[dict[str, str]] = []
    for raw in data.get("items") if isinstance(data.get("items"), list) else []:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        items.append(
            {
                "title": title[:200],
                "goal": str(raw.get("goal") or "")[:4000],
                "plot_direction": str(raw.get("plot_direction") or "")[:6000],
                "progression": str(raw.get("progression") or "")[:6000],
                "ending_hook": str(raw.get("ending_hook") or "")[:4000],
            }
        )
    if not items:
        return None
    return {
        "items": items,
        "instruction": data.get("instruction"),
        "volume_count": int(data.get("volume_count") or len(items)),
        "model_name": data.get("model_name"),
        "generated_at": data.get("generated_at"),
    }


def _goal_dict(goal: VolumeGoal, volume_title: str | None) -> dict[str, Any]:
    return {
        "id": goal.id,
        "project_id": goal.project_id,
        "volume_id": goal.volume_id,
        "volume_title": volume_title,
        "order_index": goal.order_index,
        "title": goal.title,
        "goal": goal.goal or "",
        "plot_direction": goal.plot_direction or "",
        "progression": goal.progression or "",
        "ending_hook": goal.ending_hook or "",
        "status": goal.status,
        "source": goal.source,
        "created_at": goal.created_at,
        "updated_at": goal.updated_at,
    }


def list_volumes(session: Session, project_id: str) -> list[Volume]:
    return list(
        session.exec(
            select(Volume)
            .where(Volume.project_id == project_id)
            .order_by(Volume.order_index, Volume.created_at)
        ).all()
    )


def list_volume_goals(session: Session, project_id: str) -> list[VolumeGoal]:
    return list(
        session.exec(
            select(VolumeGoal)
            .where(VolumeGoal.project_id == project_id)
            .order_by(VolumeGoal.order_index, VolumeGoal.created_at)
        ).all()
    )


def _volume_dicts(
    session: Session,
    project_id: str,
    volumes: list[Volume],
    goals: list[VolumeGoal],
) -> list[dict[str, Any]]:
    chapter_counts: dict[str | None, int] = {}
    for volume_id in session.exec(
        select(Chapter.volume_id).where(Chapter.project_id == project_id)
    ).all():
        chapter_counts[volume_id] = chapter_counts.get(volume_id, 0) + 1
    goals_by_volume = {goal.volume_id: goal.id for goal in goals if goal.volume_id}
    return [
        {
            "id": volume.id,
            "title": volume.title,
            "summary": volume.summary,
            "order_index": volume.order_index,
            "chapter_count": chapter_counts.get(volume.id, 0),
            "goal_id": goals_by_volume.get(volume.id),
        }
        for volume in volumes
    ]


def _latest_l1(session: Session, project_id: str) -> Outline | None:
    return session.exec(
        select(Outline)
        .where(Outline.project_id == project_id, Outline.level == "L1")
        .order_by(Outline.version_no.desc())
    ).first()


def build_reference_context(
    session: Session, project_id: str, *, max_chars: int = 4200
) -> str:
    parts: list[str] = []

    entries = list(
        session.exec(
            select(SettingEntry)
            .where(SettingEntry.project_id == project_id)
            .order_by(SettingEntry.category, SettingEntry.name)
        ).all()
    )
    if entries:
        lines = []
        for entry in entries[:24]:
            label = SETTING_CATEGORY_LABELS.get(entry.category, entry.category)
            summary = (entry.summary or entry.details or "").strip().replace("\n", " ")
            if summary:
                summary = summary[:160]
                lines.append(f"- [{label}] {entry.name}：{summary}")
            else:
                lines.append(f"- [{label}] {entry.name}")
        parts.append("设定资料：\n" + "\n".join(lines))

    l1 = _latest_l1(session, project_id)
    if l1 and (l1.content_md or "").strip():
        status = "已批准" if l1.status == "approved" else "草稿，仅参考"
        excerpt = (l1.content_md or "").strip()[:2000]
        parts.append(f"L1 总纲（{status}）：\n{excerpt}")

    volumes = list_volumes(session, project_id)
    if volumes:
        lines = []
        for index, volume in enumerate(volumes, start=1):
            summary = (volume.summary or "").strip().replace("\n", " ")[:160]
            line = f"- 第 {index} 卷《{volume.title}》"
            if summary:
                line += f"：{summary}"
            lines.append(line)
        parts.append("结构管理中的现有分卷：\n" + "\n".join(lines))

    from app.services import materials_service

    material_section, _material_stats = materials_service.build_inspiration_materials_context(
        session, project_id, max_chars=1400
    )
    if material_section:
        parts.append(material_section)

    context = "\n\n".join(parts)
    if len(context) > max_chars:
        context = context[: max_chars - 1] + "…"
    return context


def _context_stats(session: Session, project_id: str) -> dict[str, Any]:
    setting_count = len(
        session.exec(
            select(SettingEntry.id).where(SettingEntry.project_id == project_id)
        ).all()
    )
    l1 = _latest_l1(session, project_id)
    return {
        "setting_count": setting_count,
        "l1_ready": bool(l1 is not None and l1.status == "approved"),
        "l1_status": l1.status if l1 else None,
    }


def build_inspiration_payload(session: Session, project: Project) -> dict[str, Any]:
    project_id = project.id
    profile = get_profile(session, project_id)
    revisions = list(
        session.exec(
            select(InspirationRevision)
            .where(InspirationRevision.project_id == project_id)
            .order_by(InspirationRevision.created_at.desc())
            .limit(REVISION_PAGE_SIZE)
        ).all()
    )
    revision_count = len(
        session.exec(
            select(InspirationRevision.id).where(
                InspirationRevision.project_id == project_id
            )
        ).all()
    )
    volumes = list_volumes(session, project_id)
    goals = list_volume_goals(session, project_id)
    volumes_by_id = {volume.id: volume for volume in volumes}
    goals_payload = [
        _goal_dict(goal, volumes_by_id[goal.volume_id].title if goal.volume_id in volumes_by_id else None)
        for goal in goals
    ]
    volume_dicts = _volume_dicts(session, project_id, volumes, goals)
    proposal = _parse_proposal(profile)
    profile_payload = _profile_dict(profile, project_id)
    linked_volume_ids = {goal.volume_id for goal in goals if goal.volume_id}
    stats = {
        "premise_chars": profile_payload["premise_chars"],
        "has_premise": bool(profile_payload["premise"].strip()),
        "revision_count": revision_count,
        "volume_goal_count": len(goals),
        "confirmed_goal_count": sum(1 for goal in goals if goal.status == "confirmed"),
        "has_proposal": bool(proposal),
        "existing_volume_count": len(volumes),
        "volume_without_goal_count": sum(
            1 for volume in volumes if volume.id not in linked_volume_ids
        ),
        **_context_stats(session, project_id),
    }
    return {
        "project_id": project_id,
        "profile": profile_payload,
        "revisions": [_revision_dict(revision) for revision in revisions],
        "volume_goals": goals_payload,
        "volumes": volume_dicts,
        "proposal": proposal,
        "stats": stats,
    }


def build_overview_summary(session: Session, project_id: str) -> dict[str, Any]:
    profile = get_profile(session, project_id)
    premise = (profile.premise if profile else "").strip()
    goals = list_volume_goals(session, project_id)
    volumes = list_volumes(session, project_id)
    linked = {goal.volume_id for goal in goals if goal.volume_id}
    revision_count = len(
        session.exec(
            select(InspirationRevision.id).where(
                InspirationRevision.project_id == project_id
            )
        ).all()
    )
    return {
        "premise_chars": count_chars(premise),
        "has_premise": bool(premise),
        "revision_count": revision_count,
        "volume_goal_count": len(goals),
        "confirmed_goal_count": sum(1 for goal in goals if goal.status == "confirmed"),
        "has_proposal": bool(_parse_proposal(profile)),
        "existing_volume_count": len(volumes),
        "volume_without_goal_count": sum(
            1 for volume in volumes if volume.id not in linked
        ),
    }


def update_profile(
    session: Session,
    project: Project,
    payload: Any,
) -> dict[str, Any]:
    profile = get_profile(session, project.id)
    now = utcnow()
    if profile is None:
        profile = InspirationProfile(project_id=project.id)
    provided = getattr(payload, "model_fields_set", set())
    field_limits = {
        "premise": 20000,
        "protagonist": 4000,
        "core_conflict": 4000,
        "desired_direction": 4000,
    }
    for field, limit in field_limits.items():
        if field in provided:
            setattr(profile, field, _strip_limit(getattr(payload, field), limit))
    profile.updated_at = now
    session.add(profile)
    project.updated_at = now
    session.add(project)
    session.commit()
    session.refresh(profile)
    return _profile_dict(profile, project.id)


def _ensure_profile(session: Session, project: Project) -> InspirationProfile:
    profile = get_profile(session, project.id)
    if profile is None:
        profile = InspirationProfile(project_id=project.id)
        session.add(profile)
        session.commit()
        session.refresh(profile)
    return profile


def _record_trace(
    *,
    project_id: str,
    agent_name: str,
    prompt_version: str,
    messages: list[dict[str, str]],
    latency_ms: int,
    status: str,
    content: str | None = None,
    usage: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> None:
    record_model_trace(
        project_id=project_id,
        agent_name=agent_name,
        prompt_version=prompt_version,
        messages=messages,
        response_content=content,
        usage=usage,
        latency_ms=latency_ms,
        status=status,
        error_message=error_message,
    )


async def review_premise(
    session: Session,
    project: Project,
    instruction: str | None = None,
) -> dict[str, Any]:
    profile = get_profile(session, project.id)
    premise = (profile.premise if profile else "").strip()
    if not premise:
        raise InspirationError("请先填写并保存总概要，再进行概要审改。", 400)

    instruction_text = _strip_limit(instruction, 2000) or None
    reference_context = build_reference_context(session, project.id)
    messages = InspirationAgent.build_premise_review_messages(
        project=project,
        profile_premise=premise,
        protagonist=profile.protagonist if profile else "",
        core_conflict=profile.core_conflict if profile else "",
        desired_direction=profile.desired_direction if profile else "",
        instruction=instruction_text,
        reference_context=reference_context,
    )
    started = time.perf_counter()
    try:
        content, usage = await llm_gateway.chat(
            messages,
            temperature=0.7,
            max_tokens=4200,
            json_mode=True,
        )
    except ModelNotConfiguredError as exc:
        raise InspirationError(str(exc), 400) from exc
    except Exception as exc:  # noqa: BLE001 - 模型异常需记录并转为可读提示
        latency = int((time.perf_counter() - started) * 1000)
        _record_trace(
            project_id=project.id,
            agent_name=PREMISE_REVIEW_AGENT_NAME,
            prompt_version=PREMISE_REVIEW_PROMPT_VERSION,
            messages=messages,
            latency_ms=latency,
            status="failed",
            error_message=str(exc),
        )
        raise InspirationError(f"模型生成失败：{exc}", 502) from exc
    latency = int((time.perf_counter() - started) * 1000)

    try:
        data = InspirationAgent.parse_json(content)
        normalized = InspirationAgent.normalize_review_result(data, premise)
        review_md = InspirationAgent.render_premise_review(normalized)
    except InspirationAgentError as exc:
        _record_trace(
            project_id=project.id,
            agent_name=PREMISE_REVIEW_AGENT_NAME,
            prompt_version=PREMISE_REVIEW_PROMPT_VERSION,
            messages=messages,
            latency_ms=latency,
            status="parse_error",
            content=content,
            usage=usage,
            error_message=str(exc),
        )
        raise InspirationError(f"模型返回内容无法解析：{exc}", 502) from exc

    _record_trace(
        project_id=project.id,
        agent_name=PREMISE_REVIEW_AGENT_NAME,
        prompt_version=PREMISE_REVIEW_PROMPT_VERSION,
        messages=messages,
        latency_ms=latency,
        status="success",
        content=content,
        usage=usage,
    )

    revision = InspirationRevision(
        project_id=project.id,
        kind="premise_review",
        instruction=instruction_text,
        input_premise=premise,
        review_md=review_md,
        revised_premise=normalized["revised_premise"],
        model_name=llm_gateway.model or "",
        prompt_version=PREMISE_REVIEW_PROMPT_VERSION,
    )
    session.add(revision)
    session.commit()
    session.refresh(revision)
    return {
        "revision": _revision_dict(revision),
        "profile": _profile_dict(profile, project.id),
    }


def adopt_revision(
    session: Session, project: Project, revision_id: str
) -> dict[str, Any]:
    revision = session.get(InspirationRevision, revision_id)
    if revision is None or revision.project_id != project.id:
        raise InspirationError("审改记录不存在", 404)
    profile = _ensure_profile(session, project)
    now = utcnow()
    profile.premise = (revision.revised_premise or "").strip()[:20000]
    profile.updated_at = now
    revision.adopted_at = now
    project.updated_at = now
    session.add(profile)
    session.add(revision)
    session.add(project)
    session.commit()
    session.refresh(profile)
    session.refresh(revision)
    return {
        "profile": _profile_dict(profile, project.id),
        "revision": _revision_dict(revision),
    }


def _save_proposal(
    session: Session,
    project: Project,
    profile: InspirationProfile,
    data: dict[str, Any],
) -> None:
    profile.volume_proposal_json = json.dumps(data, ensure_ascii=False)
    profile.updated_at = utcnow()
    session.add(profile)
    project.updated_at = profile.updated_at
    session.add(project)
    session.commit()
    session.refresh(profile)


async def generate_volume_proposal(
    session: Session,
    project: Project,
    *,
    instruction: str | None = None,
    volume_count: int = 3,
) -> dict[str, Any]:
    if volume_count < 1 or volume_count > 8:
        raise InspirationError("卷数需在 1 到 8 卷之间。", 400)
    profile = get_profile(session, project.id)
    premise = (profile.premise if profile else "").strip()
    if not premise:
        raise InspirationError("请先填写并保存总概要，再让 AI 推演卷目标。", 400)

    instruction_text = _strip_limit(instruction, 2000) or None
    reference_context = build_reference_context(session, project.id)
    messages = InspirationAgent.build_volume_plan_messages(
        project=project,
        profile_premise=premise,
        protagonist=profile.protagonist if profile else "",
        core_conflict=profile.core_conflict if profile else "",
        desired_direction=profile.desired_direction if profile else "",
        reference_context=reference_context,
        volume_count=volume_count,
        instruction=instruction_text,
    )
    started = time.perf_counter()
    try:
        content, usage = await llm_gateway.chat(
            messages,
            temperature=0.65,
            max_tokens=6000,
            json_mode=True,
        )
    except ModelNotConfiguredError as exc:
        raise InspirationError(str(exc), 400) from exc
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - started) * 1000)
        _record_trace(
            project_id=project.id,
            agent_name=VOLUME_PLAN_AGENT_NAME,
            prompt_version=VOLUME_PLAN_PROMPT_VERSION,
            messages=messages,
            latency_ms=latency,
            status="failed",
            error_message=str(exc),
        )
        raise InspirationError(f"模型生成失败：{exc}", 502) from exc
    latency = int((time.perf_counter() - started) * 1000)

    try:
        data = InspirationAgent.parse_json(content)
        items = InspirationAgent.normalize_volume_items(data)
    except InspirationAgentError as exc:
        _record_trace(
            project_id=project.id,
            agent_name=VOLUME_PLAN_AGENT_NAME,
            prompt_version=VOLUME_PLAN_PROMPT_VERSION,
            messages=messages,
            latency_ms=latency,
            status="parse_error",
            content=content,
            usage=usage,
            error_message=str(exc),
        )
        raise InspirationError(f"模型返回内容无法解析：{exc}", 502) from exc

    _record_trace(
        project_id=project.id,
        agent_name=VOLUME_PLAN_AGENT_NAME,
        prompt_version=VOLUME_PLAN_PROMPT_VERSION,
        messages=messages,
        latency_ms=latency,
        status="success",
        content=content,
        usage=usage,
    )

    proposal_data = {
        "items": items[:volume_count],
        "instruction": instruction_text,
        "volume_count": len(items[:volume_count]),
        "model_name": llm_gateway.model or "",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    assert profile is not None
    _save_proposal(session, project, profile, proposal_data)
    return {
        "proposal": _parse_proposal(profile),
        "profile": _profile_dict(profile, project.id),
    }


def dismiss_proposal(session: Session, project: Project) -> dict[str, Any]:
    profile = get_profile(session, project.id)
    if profile is None or not _parse_proposal(profile):
        raise InspirationError("当前没有可放弃的卷目标提案。", 400)
    profile.volume_proposal_json = "{}"
    profile.updated_at = utcnow()
    project.updated_at = profile.updated_at
    session.add(profile)
    session.add(project)
    session.commit()
    return build_inspiration_payload(session, project)


def adopt_proposal(session: Session, project: Project) -> dict[str, Any]:
    profile = get_profile(session, project.id)
    proposal = _parse_proposal(profile)
    if profile is None or proposal is None:
        raise InspirationError("当前没有可采用的卷目标提案。", 400)

    items = proposal["items"]
    volumes = list_volumes(session, project.id)
    goals = list_volume_goals(session, project.id)
    goals_by_volume = {goal.volume_id: goal for goal in goals if goal.volume_id}

    # 新提案会替换尚未关联分卷的草稿；已关联到结构管理分卷的卷目标保留并更新。
    for goal in goals:
        if goal.volume_id is None:
            session.delete(goal)
    session.flush()

    next_order = max((volume.order_index for volume in volumes), default=-1) + 1
    now = utcnow()
    for index, item in enumerate(items):
        volume = volumes[index] if index < len(volumes) else None
        if volume is None:
            volume = Volume(
                project_id=project.id,
                title=item["title"][:200],
                summary=item["goal"][:4000] or item["plot_direction"][:4000],
                order_index=next_order,
            )
            next_order += 1
            session.add(volume)
            session.flush()
            volumes.append(volume)
        goal = goals_by_volume.get(volume.id)
        if goal is None:
            goal = VolumeGoal(
                project_id=project.id,
                volume_id=volume.id,
                order_index=index,
                title=item["title"],
                status="confirmed",
                source="ai",
            )
        goal.order_index = index
        goal.title = item["title"][:200]
        goal.goal = item["goal"][:4000]
        goal.plot_direction = item["plot_direction"][:6000]
        goal.progression = item["progression"][:6000]
        goal.ending_hook = item["ending_hook"][:4000]
        goal.status = "confirmed"
        goal.source = "ai"
        goal.updated_at = now
        session.add(goal)

    profile.volume_proposal_json = "{}"
    profile.updated_at = now
    project.updated_at = now
    session.add(profile)
    session.add(project)
    session.commit()
    return build_inspiration_payload(session, project)


def create_volume_goal(
    session: Session,
    project: Project,
    payload: Any,
) -> dict[str, Any]:
    title = _strip_limit(getattr(payload, "title", ""), 200)
    if not title:
        raise InspirationError("卷名不能为空。", 400)
    status = getattr(payload, "status", "draft") or "draft"
    if status not in ALLOWED_GOAL_STATUSES:
        raise InspirationError("卷目标状态只能是 draft 或 confirmed。", 400)
    volume_id = getattr(payload, "volume_id", None) or None
    volume_title = None
    if volume_id:
        volume = session.get(Volume, volume_id)
        if volume is None or volume.project_id != project.id:
            raise InspirationError("关联的分卷不存在。", 404)
        exists = session.exec(
            select(VolumeGoal).where(
                VolumeGoal.project_id == project.id,
                VolumeGoal.volume_id == volume_id,
            )
        ).first()
        if exists is not None:
            raise InspirationError("该分卷已有卷目标，请直接编辑原目标。", 409)
        volume_title = volume.title
    goals = list_volume_goals(session, project.id)
    next_order = max((goal.order_index for goal in goals), default=-1) + 1
    goal = VolumeGoal(
        project_id=project.id,
        volume_id=volume_id,
        order_index=next_order,
        title=title,
        goal=_strip_limit(getattr(payload, "goal", ""), 4000),
        plot_direction=_strip_limit(getattr(payload, "plot_direction", ""), 6000),
        progression=_strip_limit(getattr(payload, "progression", ""), 6000),
        ending_hook=_strip_limit(getattr(payload, "ending_hook", ""), 4000),
        status=status,
        source="manual",
    )
    project.updated_at = utcnow()
    session.add(goal)
    session.add(project)
    session.commit()
    session.refresh(goal)
    return _goal_dict(goal, volume_title)


def update_volume_goal(
    session: Session,
    project: Project,
    goal_id: str,
    payload: Any,
) -> dict[str, Any]:
    goal = session.get(VolumeGoal, goal_id)
    if goal is None or goal.project_id != project.id:
        raise InspirationError("卷目标不存在。", 404)
    provided = getattr(payload, "model_fields_set", set())
    limits = {
        "title": 200,
        "goal": 4000,
        "plot_direction": 6000,
        "progression": 6000,
        "ending_hook": 4000,
    }
    for field, limit in limits.items():
        if field in provided:
            value = _strip_limit(getattr(payload, field), limit)
            if field == "title" and not value:
                raise InspirationError("卷名不能为空。", 400)
            setattr(goal, field, value)
    if "status" in provided and getattr(payload, "status", None):
        status = getattr(payload, "status")
        if status not in ALLOWED_GOAL_STATUSES:
            raise InspirationError("卷目标状态只能是 draft 或 confirmed。", 400)
        goal.status = status
    goal.updated_at = utcnow()
    project.updated_at = goal.updated_at
    session.add(goal)
    session.add(project)
    session.commit()
    session.refresh(goal)
    volume = session.get(Volume, goal.volume_id) if goal.volume_id else None
    return _goal_dict(goal, volume.title if volume else None)


def delete_volume_goal(
    session: Session, project: Project, goal_id: str
) -> None:
    goal = session.get(VolumeGoal, goal_id)
    if goal is None or goal.project_id != project.id:
        raise InspirationError("卷目标不存在。", 404)
    session.delete(goal)
    project.updated_at = utcnow()
    session.add(project)
    session.commit()


def build_project_volume_goals_context(
    session: Session, project_id: str, *, max_chars: int = 1200
) -> str:
    """汇总已确认的卷目标，供大纲/章节规划等上游规划环节联动参考。"""
    goals = session.exec(
        select(VolumeGoal)
        .where(VolumeGoal.project_id == project_id)
        .order_by(VolumeGoal.order_index, VolumeGoal.created_at)
    ).all()
    confirmed = [goal for goal in goals if (goal.status or "") == "confirmed"]
    if not confirmed:
        return ""
    lines = ["作者已确认的卷目标（章节规划与蓝图必须服务这些目标）："]
    for goal in confirmed:
        volume = session.get(Volume, goal.volume_id) if goal.volume_id else None
        title = volume.title if volume is not None else (goal.title or "未命名分卷")
        parts = [f"- 《{title}》"]
        if goal.goal and goal.goal.strip():
            parts.append(f"目标：{goal.goal.strip()}")
        if goal.plot_direction and goal.plot_direction.strip():
            parts.append(f"情节方向：{goal.plot_direction.strip()}")
        if goal.progression and goal.progression.strip():
            parts.append(f"推进安排：{goal.progression.strip()}")
        if goal.ending_hook and goal.ending_hook.strip():
            parts.append(f"卷末钩子：{goal.ending_hook.strip()}")
        lines.append("；".join(parts))
    return "\n".join(lines)[:max_chars]


def build_chapter_volume_goal_context(session: Session, chapter: Chapter) -> str:
    """为属于某个分卷的章节提供已确认的卷目标，作为正文/审稿/修复参考。"""
    if not chapter.volume_id:
        return ""
    goal = session.exec(
        select(VolumeGoal).where(
            VolumeGoal.project_id == chapter.project_id,
            VolumeGoal.volume_id == chapter.volume_id,
            VolumeGoal.status == "confirmed",
        )
    ).first()
    if goal is None:
        return ""
    volume = session.get(Volume, chapter.volume_id)
    volume_title = volume.title if volume else goal.title
    lines = [f"本卷目标（作者已确认，卷名：{volume_title}）："]
    lines.append(f"- 本卷目标：{goal.goal.strip() or '待补充'}")
    if goal.plot_direction.strip():
        lines.append(f"- 情节方向：{goal.plot_direction.strip()}")
    if goal.progression.strip():
        lines.append(f"- 推进安排：{goal.progression.strip()}")
    if goal.ending_hook.strip():
        lines.append(f"- 卷末钩子：{goal.ending_hook.strip()}")
    return "\n".join(lines)[:1600]