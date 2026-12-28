from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from sqlmodel import Field, SQLModel, UniqueConstraint


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


class Project(SQLModel, table=True):
    __tablename__ = "projects"

    id: str = Field(default_factory=new_id, primary_key=True)
    user_id: str = Field(default="local", index=True)
    title: str
    genre: str | None = None
    sub_genre: str | None = None
    logline: str | None = None
    style_guide: str | None = None
    target_words: int | None = None
    chapter_target_words: int | None = None
    current_stage: str = Field(default="setup", index=True)
    settings_json: str = Field(default="{}")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Outline(SQLModel, table=True):
    __tablename__ = "outlines"
    __table_args__ = (
        UniqueConstraint("project_id", "level", "version_no", name="uq_outline_version"),
    )

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    level: str = Field(index=True)  # L1 / L2 / CHAPTER_PLAN
    version_no: int = Field(default=1)
    title: str | None = None
    content_md: str | None = None
    structured_json: str = Field(default="{}")
    status: str = Field(default="draft", index=True)
    locked: bool = Field(default=False)
    source: str = Field(default="manual")
    prompt_version: str | None = None
    model_name: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class Volume(SQLModel, table=True):
    __tablename__ = "volumes"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    title: str
    summary: str | None = None
    target_words: int | None = None
    order_index: int = Field(default=0, index=True)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Chapter(SQLModel, table=True):
    __tablename__ = "chapters"
    __table_args__ = (
        UniqueConstraint("project_id", "chapter_no", name="uq_chapter_no"),
    )

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    volume_id: str | None = Field(default=None, index=True)
    chapter_no: int = Field(index=True)
    title: str | None = None
    status: str = Field(default="planned", index=True)
    word_count: int = Field(default=0)
    target_words: int | None = None
    summary: str | None = None
    recap: str | None = None
    current_version_id: str | None = None
    blueprint_json: str = Field(default="{}")
    blueprint_status: str = Field(default="empty")
    locked: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ChapterVersion(SQLModel, table=True):
    __tablename__ = "chapter_versions"
    __table_args__ = (
        UniqueConstraint("chapter_id", "version_no", name="uq_chapter_version_no"),
    )

    id: str = Field(default_factory=new_id, primary_key=True)
    chapter_id: str = Field(index=True)
    version_no: int = Field(index=True)
    parent_version_id: str | None = None
    kind: str = Field(default="manual_save", index=True)
    label: str | None = None
    content_md: str | None = None
    structured_json: str = Field(default="{}")
    content_hash: str = Field(index=True)
    source: str = Field(default="manual")
    prompt_version: str | None = None
    model_name: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    created_by: str = Field(default="local")
    created_at: datetime = Field(default_factory=utcnow)


class ChapterReview(SQLModel, table=True):
    __tablename__ = "chapter_reviews"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    chapter_id: str = Field(index=True)
    draft_version_id: str | None = Field(default=None, index=True)
    fix_version_id: str | None = Field(default=None, index=True)
    round_no: int = Field(default=1, index=True)
    status: str = Field(default="completed", index=True)
    score: int | None = None
    passed: bool = Field(default=False, index=True)
    summary: str | None = None
    issues_json: str = Field(default="[]")
    prompt_version: str | None = None
    model_name: str | None = None
    meta_json: str = Field(default="{}")
    created_at: datetime = Field(default_factory=utcnow)


class FactEvent(SQLModel, table=True):
    __tablename__ = "fact_events"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    chapter_id: str | None = Field(default=None, index=True)
    chapter_version_id: str | None = Field(default=None, index=True)
    event_type: str = Field(default="fact", index=True)
    # fact / state_change / foreshadow_plant / foreshadow_advance / foreshadow_recover
    entity_type: str | None = Field(default=None, index=True)
    entity_name: str | None = Field(default=None, index=True)
    content: str
    payload_json: str = Field(default="{}")
    source: str = Field(default="ai", index=True)
    status: str = Field(default="proposed", index=True)
    # proposed / confirmed / rejected
    confidence: float | None = None
    created_at: datetime = Field(default_factory=utcnow)
    confirmed_at: datetime | None = None


class SettingEntry(SQLModel, table=True):
    __tablename__ = "setting_entries"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    category: str = Field(index=True)  # character / faction / location / item / world
    name: str
    role: str | None = None
    status: str = Field(default="active", index=True)
    summary: str | None = None
    details: str | None = None
    tags_json: str = Field(default="[]")
    first_chapter_no: int | None = None
    last_chapter_no: int | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SettingRelationship(SQLModel, table=True):
    __tablename__ = "setting_relationships"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    source_id: str = Field(index=True)
    target_id: str = Field(index=True)
    relation_type: str
    description: str | None = None
    status: str = Field(default="active")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class CharacterStateEvent(SQLModel, table=True):
    __tablename__ = "character_state_events"
    __table_args__ = (
        UniqueConstraint("entry_id", "chapter_no", name="uq_character_state_entry_chapter"),
    )

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    entry_id: str = Field(index=True)
    chapter_id: str | None = Field(default=None, index=True)
    chapter_no: int = Field(index=True)
    status: str = Field(default="active", index=True)
    # active 在场 / inactive 退场 / dead 死亡 / missing 失踪 / unknown 未知 / flashback 回忆提及
    location: str | None = None
    summary: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ConsistencyDismissal(SQLModel, table=True):
    __tablename__ = "consistency_dismissals"
    __table_args__ = (
        UniqueConstraint("project_id", "issue_key", name="uq_consistency_dismissal_key"),
    )

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    issue_key: str = Field(index=True)
    note: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class WritingGoal(SQLModel, table=True):
    __tablename__ = "writing_goals"
    __table_args__ = (
        UniqueConstraint("project_id", name="uq_writing_goal_project"),
    )

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    daily_word_goal: int = Field(default=2000)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class InspirationProfile(SQLModel, table=True):
    __tablename__ = "inspiration_profiles"
    __table_args__ = (
        UniqueConstraint("project_id", name="uq_inspiration_profile_project"),
    )

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    premise: str = Field(default="")
    protagonist: str = Field(default="")
    core_conflict: str = Field(default="")
    desired_direction: str = Field(default="")
    volume_proposal_json: str = Field(default="{}")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class InspirationRevision(SQLModel, table=True):
    __tablename__ = "inspiration_revisions"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    kind: str = Field(default="premise_review", index=True)
    instruction: str | None = None
    input_premise: str
    review_md: str
    revised_premise: str
    model_name: str | None = None
    prompt_version: str = Field(default="inspiration_premise_v1")
    adopted_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow, index=True)


class VolumeGoal(SQLModel, table=True):
    __tablename__ = "volume_goals"
    __table_args__ = (
        UniqueConstraint("project_id", "volume_id", name="uq_volume_goal_volume"),
    )

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    volume_id: str | None = Field(default=None, index=True)
    order_index: int = Field(default=0, index=True)
    title: str
    goal: str = Field(default="")
    plot_direction: str = Field(default="")
    progression: str = Field(default="")
    ending_hook: str = Field(default="")
    status: str = Field(default="draft", index=True)
    source: str = Field(default="manual")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class MaterialItem(SQLModel, table=True):
    __tablename__ = "material_items"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    kind: str = Field(default="template", index=True)
    stage: str = Field(default="draft", index=True)
    title: str
    content: str
    note: str = Field(default="")
    tags: str = Field(default="")
    is_active: bool = Field(default=False, index=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    updated_at: datetime = Field(default_factory=utcnow)


class SubmissionProfile(SQLModel, table=True):
    __tablename__ = "submission_profiles"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True, unique=True)
    pen_name: str = Field(default="")
    contact: str = Field(default="")
    target_platform: str = Field(default="")
    genre_tags: str = Field(default="")
    word_count_note: str = Field(default="")
    completion_status: str = Field(default="")
    selling_points: str = Field(default="")
    synopsis: str = Field(default="")
    outline_md: str = Field(default="")
    character_intro: str = Field(default="")
    author_intro: str = Field(default="")
    notes: str = Field(default="")
    ai_model_name: str = Field(default="")
    ai_generated_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ReverseAnalysisReport(SQLModel, table=True):
    __tablename__ = "reverse_analysis_reports"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(index=True)
    title: str | None = Field(default=None, index=True)
    prompt_version: str = Field(default="reverse_analysis_v1", index=True)
    content_md: str
    stats_json: str = Field(default="{}")
    usage_json: str = Field(default="{}")
    created_at: datetime = Field(default_factory=utcnow, index=True)


class Job(SQLModel, table=True):
    __tablename__ = "jobs"

    id: str = Field(default_factory=new_id, primary_key=True)
    idempotency_key: str | None = Field(default=None, unique=True, index=True)
    project_id: str = Field(index=True)
    chapter_id: str | None = Field(default=None, index=True)
    job_type: str = Field(index=True)
    status: str = Field(default="queued", index=True)
    progress: int = Field(default=0)
    stage_message: str | None = None
    input_json: str = Field(default="{}")
    result_json: str = Field(default="{}")
    checkpoint_json: str = Field(default="{}")
    error_code: str | None = None
    error_message: str | None = None
    lease_owner: str | None = None
    lease_until: datetime | None = None
    attempts: int = Field(default=0)
    max_attempts: int = Field(default=3)
    created_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None

    def _checkpoint_data(self) -> dict | None:
        try:
            data = json.loads(self.checkpoint_json or "{}")
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(data, dict) or not str(data.get("content") or "").strip():
            return None
        return data

    @property
    def has_checkpoint(self) -> bool:
        return self._checkpoint_data() is not None

    @property
    def checkpoint_meta(self) -> dict | None:
        data = self._checkpoint_data()
        if data is None:
            return None
        content = str(data.get("content") or "")
        try:
            length = int(data.get("length") or len(content))
        except (TypeError, ValueError):
            length = len(content)
        return {
            "phase": str(data.get("phase") or ""),
            "length": length,
            "truncated": bool(data.get("truncated")),
            "updated_at": data.get("updated_at"),
        }


class JobEvent(SQLModel, table=True):
    __tablename__ = "job_events"
    __table_args__ = (
        UniqueConstraint("job_id", "sequence", name="uq_job_events_job_sequence"),
    )

    id: str = Field(default_factory=new_id, primary_key=True)
    job_id: str = Field(index=True)
    project_id: str = Field(index=True)
    sequence: int = Field(index=True)
    event_type: str = Field(index=True)
    data_json: str = Field(default="{}")
    created_at: datetime = Field(default_factory=utcnow)


class PromptOverride(SQLModel, table=True):
    """提示词默认快照与本地覆盖；只保存豆包写作自己的提示词，不导入外部文本。"""

    __tablename__ = "prompt_overrides"

    id: str = Field(default_factory=new_id, primary_key=True)
    prompt_id: str = Field(index=True, unique=True)
    label: str
    group: str = Field(default="通用", index=True)
    description: str = Field(default="")
    default_text: str
    override_text: str = Field(default="")
    enabled: bool = Field(default=True, index=True)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class GenerationSettings(SQLModel, table=True):
    """全局生成参数（输出上限、并发、超时、字数、上下文预算与检查规则）。"""

    __tablename__ = "generation_settings"

    id: str = Field(default="global", primary_key=True)
    config_json: str = Field(default="{}")
    updated_at: datetime = Field(default_factory=utcnow)


class ModelTrace(SQLModel, table=True):
    __tablename__ = "model_traces"

    id: str = Field(default_factory=new_id, primary_key=True)
    job_id: str | None = Field(default=None, index=True)
    project_id: str = Field(index=True)
    chapter_id: str | None = Field(default=None, index=True)
    agent_name: str = Field(index=True)
    prompt_version: str = Field(default="v1")
    model_name: str | None = None
    request_json: str = Field(default="{}")
    response_json: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    status: str = Field(default="success")
    error_message: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
