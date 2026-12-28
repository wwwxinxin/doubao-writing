from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    genre: str | None = None
    sub_genre: str | None = None
    logline: str | None = None
    style_guide: str | None = None
    target_words: int | None = Field(default=None, ge=1)
    chapter_target_words: int | None = Field(default=None, ge=100, le=20000)


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    genre: str | None = None
    sub_genre: str | None = None
    logline: str | None = None
    style_guide: str | None = None
    target_words: int | None = Field(default=None, ge=1)
    chapter_target_words: int | None = Field(default=None, ge=100, le=20000)
    current_stage: str | None = None


class ReviewConfigUpdate(BaseModel):
    template_id: str | None = Field(default=None, max_length=50)
    focus_categories: list[str] = Field(default_factory=list)
    ignored_categories: list[str] = Field(default_factory=list)
    severity_overrides: dict[str, str] = Field(default_factory=dict)
    extra_instruction: str = Field(default="", max_length=2000)


class ReviewConfigRead(BaseModel):
    categories: dict[str, str]
    severity_levels: dict[str, str]
    templates: list[dict[str, Any]]
    config: dict[str, Any]


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    genre: str | None
    sub_genre: str | None
    logline: str | None
    style_guide: str | None
    target_words: int | None
    chapter_target_words: int | None
    current_stage: str
    created_at: datetime
    updated_at: datetime
    chapter_count: int = 0
    total_words: int = 0
    volume_count: int = 0


class ReverseAnalysisReportSummary(BaseModel):
    id: str
    title: str
    prompt_version: str
    stats: dict[str, int] = {}
    created_at: datetime


class ReverseAnalysisReportUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ReverseAnalysisReportRead(ReverseAnalysisReportSummary):
    markdown: str


class ReverseAnalysisResponse(ReverseAnalysisReportRead):
    usage: dict[str, Any] = {}


class ReverseAnalysisReportPage(BaseModel):
    items: list[ReverseAnalysisReportSummary] = []
    total: int = 0
    offset: int = 0
    limit: int = 10
    query: str = ""


class ChapterCreate(BaseModel):
    chapter_no: int | None = Field(default=None, ge=1)
    title: str | None = None
    volume_id: str | None = None
    target_words: int | None = Field(default=None, ge=100, le=20000)


class ChapterUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    recap: str | None = Field(default=None, max_length=4000)
    volume_id: str | None = None
    target_words: int | None = Field(default=None, ge=100, le=20000)


class ChapterMoveRequest(BaseModel):
    direction: str = Field(pattern="^(up|down)$")


class VolumeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    summary: str | None = Field(default=None, max_length=2000)
    target_words: int | None = Field(default=None, ge=100, le=50000000)
    order_index: int | None = Field(default=None, ge=0)


class VolumeUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    summary: str | None = Field(default=None, max_length=2000)
    target_words: int | None = Field(default=None, ge=100, le=50000000)
    order_index: int | None = Field(default=None, ge=0)


class VolumeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    title: str
    summary: str | None
    target_words: int | None
    order_index: int
    created_at: datetime
    updated_at: datetime


class ChapterLockUpdate(BaseModel):
    locked: bool


class ChapterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    volume_id: str | None = None
    chapter_no: int
    title: str | None
    status: str
    word_count: int
    target_words: int | None = None
    summary: str | None
    recap: str | None
    current_version_id: str | None
    blueprint_status: str
    locked: bool
    updated_at: datetime


class ChapterContentRead(BaseModel):
    chapter_id: str
    content_md: str
    version_id: str | None
    version_no: int | None
    word_count: int


class ContentSave(BaseModel):
    content_md: str = ""
    label: str | None = None


class ChapterRecapGenerateResponse(BaseModel):
    chapter_id: str
    recap: str
    version_id: str | None
    prompt_version: str
    model_name: str | None


class ChapterVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    chapter_id: str
    version_no: int
    kind: str
    label: str | None
    content_md: str | None
    source: str
    model_name: str | None
    created_at: datetime


class VersionCompareVersionInfo(BaseModel):
    id: str
    version_no: int
    label: str | None
    kind: str
    created_at: datetime
    word_count: int
    char_count: int
    content_md: str = ""


class VersionCompareStats(BaseModel):
    left_chars: int
    right_chars: int
    added_chars: int
    removed_chars: int
    unchanged_chars: int
    similarity: float
    has_changes: bool
    changed_blocks: int


class VersionCompareSegment(BaseModel):
    op: str
    text: str


class VersionCompareBlock(BaseModel):
    type: str
    lines: list[str] = Field(default_factory=list)
    old_segments: list[VersionCompareSegment] = Field(default_factory=list)
    new_segments: list[VersionCompareSegment] = Field(default_factory=list)


class VersionCompareRead(BaseModel):
    chapter_id: str
    left: VersionCompareVersionInfo
    right: VersionCompareVersionInfo
    stats: VersionCompareStats
    blocks: list[VersionCompareBlock] = Field(default_factory=list)


class OutlineGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=4000)


class ChapterPlanGenerateRequest(OutlineGenerateRequest):
    chapter_count: int = Field(default=12, ge=1, le=100)


class OutlineUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    content_md: str | None = None


class OutlineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    level: str
    version_no: int
    title: str | None
    content_md: str | None
    structured_json: str
    status: str
    locked: bool
    source: str
    prompt_version: str | None
    model_name: str | None
    created_at: datetime


class ChapterPlanGenerateResponse(BaseModel):
    outline: OutlineRead
    created: int
    updated: int
    skipped: int


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    chapter_id: str | None
    job_type: str
    status: str
    progress: int
    stage_message: str | None
    result_json: str
    has_checkpoint: bool = False
    checkpoint_meta: dict | None = None
    error_code: str | None
    error_message: str | None
    attempts: int
    max_attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class BlueprintSaveRequest(BaseModel):
    blueprint: dict


class BlueprintRead(BaseModel):
    chapter_id: str
    blueprint: dict
    blueprint_status: str
    version_id: str | None
    version_no: int | None


class ReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    chapter_id: str
    draft_version_id: str | None
    fix_version_id: str | None
    round_no: int
    status: str
    score: int | None
    passed: bool
    summary: str | None
    issues: list[dict[str, Any]] = []
    prompt_version: str | None
    model_name: str | None
    created_at: datetime
    auto_digest: dict[str, Any] | None = None
    precheck_stats: dict[str, Any] | None = None
    skipped_model_review: bool | None = None
    issue_closure: dict[str, Any] | None = None
    consensus_recheck: dict[str, Any] | None = None


class FactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    chapter_id: str | None
    chapter_version_id: str | None
    event_type: str
    entity_type: str | None
    entity_name: str | None
    content: str
    payload: dict[str, Any] = {}
    source: str
    status: str
    confidence: float | None
    created_at: datetime
    confirmed_at: datetime | None


class FactManualCreateRequest(BaseModel):
    event_type: str = "fact"
    entity_type: str | None = "other"
    entity_name: str | None = None
    content: str
    chapter_id: str | None = None
    foreshadow_title: str | None = None


class FactUpdateRequest(BaseModel):
    event_type: str | None = None
    entity_type: str | None = None
    entity_name: str | None = None
    content: str | None = None
    status: str | None = None
    foreshadow_title: str | None = None


class ForeshadowManualCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    operation: str = Field(default="plant")
    content: str = Field(min_length=1, max_length=4000)
    chapter_id: str | None = None
    target_key: str | None = Field(default=None, max_length=200)


class ContinuityOverviewRead(BaseModel):
    progress_chapter_no: int
    entity_count: int
    foreshadow_count: int
    open_foreshadow_count: int
    stale_foreshadow_count: int
    entities: list[dict[str, Any]]
    foreshadows: list[dict[str, Any]]
    timeline: list[dict[str, Any]] = []


class SettingEntryCreate(BaseModel):
    category: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=100)
    role: str | None = Field(default=None, max_length=100)
    status: str = Field(default="active", max_length=30)
    summary: str | None = Field(default=None, max_length=1000)
    details: str | None = Field(default=None, max_length=20000)
    tags: list[str] = Field(default_factory=list)
    first_chapter_no: int | None = Field(default=None, ge=1, le=10000)
    last_chapter_no: int | None = Field(default=None, ge=1, le=10000)


class SettingEntryUpdate(BaseModel):
    category: str | None = Field(default=None, min_length=1, max_length=30)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    role: str | None = Field(default=None, max_length=100)
    status: str | None = Field(default=None, max_length=30)
    summary: str | None = Field(default=None, max_length=1000)
    details: str | None = Field(default=None, max_length=20000)
    tags: list[str] | None = None
    first_chapter_no: int | None = Field(default=None, ge=1, le=10000)
    last_chapter_no: int | None = Field(default=None, ge=1, le=10000)


class SettingEntryRead(BaseModel):
    id: str
    project_id: str
    category: str
    name: str
    role: str | None = None
    status: str
    summary: str | None = None
    details: str | None = None
    tags: list[str] = Field(default_factory=list)
    first_chapter_no: int | None = None
    last_chapter_no: int | None = None
    created_at: datetime
    updated_at: datetime


class SettingRelationshipCreate(BaseModel):
    source_id: str = Field(min_length=1, max_length=64)
    target_id: str = Field(min_length=1, max_length=64)
    relation_type: str = Field(min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=2000)
    status: str = Field(default="active", max_length=30)


class SettingRelationshipUpdate(BaseModel):
    source_id: str | None = Field(default=None, min_length=1, max_length=64)
    target_id: str | None = Field(default=None, min_length=1, max_length=64)
    relation_type: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=2000)
    status: str | None = Field(default=None, max_length=30)


class CharacterStateCreateRequest(BaseModel):
    entry_id: str = Field(min_length=1, max_length=64)
    chapter_id: str | None = None
    chapter_no: int | None = Field(default=None, ge=1, le=10000)
    status: str = Field(default="active", max_length=30)
    location: str | None = Field(default=None, max_length=200)
    summary: str = Field(default="", max_length=4000)


class CharacterStateUpdateRequest(BaseModel):
    chapter_id: str | None = None
    chapter_no: int | None = Field(default=None, ge=1, le=10000)
    status: str | None = Field(default=None, max_length=30)
    location: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, max_length=4000)


class ConsistencyIssueRequest(BaseModel):
    issue_key: str = Field(min_length=1, max_length=300)
    note: str | None = Field(default=None, max_length=500)


class InspirationProfileUpdate(BaseModel):
    premise: str | None = Field(default=None, max_length=20000)
    protagonist: str | None = Field(default=None, max_length=4000)
    core_conflict: str | None = Field(default=None, max_length=4000)
    desired_direction: str | None = Field(default=None, max_length=4000)


class InspirationProfileRead(BaseModel):
    project_id: str
    premise: str
    protagonist: str
    core_conflict: str
    desired_direction: str
    premise_chars: int
    created_at: datetime | None = None
    updated_at: datetime | None = None


class InspirationReviewRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=2000)


class InspirationRevisionRead(BaseModel):
    id: str
    project_id: str
    kind: str
    instruction: str | None = None
    input_premise: str
    review_md: str
    revised_premise: str
    model_name: str | None = None
    prompt_version: str
    adopted_at: datetime | None = None
    created_at: datetime


class InspirationReviewResponse(BaseModel):
    revision: InspirationRevisionRead
    profile: InspirationProfileRead


class InspirationAdoptResponse(BaseModel):
    profile: InspirationProfileRead
    revision: InspirationRevisionRead


class InspirationVolumeGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=2000)
    volume_count: int = Field(default=3, ge=1, le=8)


class InspirationVolumeItem(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    goal: str = Field(default="", max_length=4000)
    plot_direction: str = Field(default="", max_length=6000)
    progression: str = Field(default="", max_length=6000)
    ending_hook: str = Field(default="", max_length=4000)


class InspirationVolumeGoalCreate(BaseModel):
    volume_id: str | None = Field(default=None, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    goal: str = Field(default="", max_length=4000)
    plot_direction: str = Field(default="", max_length=6000)
    progression: str = Field(default="", max_length=6000)
    ending_hook: str = Field(default="", max_length=4000)
    status: Literal["draft", "confirmed"] = "draft"


class InspirationVolumeGoalUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    goal: str | None = Field(default=None, max_length=4000)
    plot_direction: str | None = Field(default=None, max_length=6000)
    progression: str | None = Field(default=None, max_length=6000)
    ending_hook: str | None = Field(default=None, max_length=4000)
    status: Literal["draft", "confirmed"] | None = None


class InspirationVolumeGoalRead(BaseModel):
    id: str
    project_id: str
    volume_id: str | None = None
    volume_title: str | None = None
    order_index: int
    title: str
    goal: str
    plot_direction: str
    progression: str
    ending_hook: str
    status: str
    source: str
    created_at: datetime
    updated_at: datetime


class InspirationProposalRead(BaseModel):
    items: list[InspirationVolumeItem] = Field(default_factory=list)
    instruction: str | None = None
    volume_count: int = 0
    model_name: str | None = None
    generated_at: str | None = None


class InspirationVolumeOption(BaseModel):
    id: str
    title: str
    summary: str | None = None
    order_index: int
    chapter_count: int = 0
    goal_id: str | None = None


class InspirationStatsRead(BaseModel):
    premise_chars: int
    has_premise: bool
    revision_count: int
    volume_goal_count: int
    confirmed_goal_count: int
    has_proposal: bool
    existing_volume_count: int
    volume_without_goal_count: int
    setting_count: int = 0
    l1_ready: bool = False
    l1_status: str | None = None


class InspirationPayloadRead(BaseModel):
    project_id: str
    profile: InspirationProfileRead
    revisions: list[InspirationRevisionRead] = Field(default_factory=list)
    volume_goals: list[InspirationVolumeGoalRead] = Field(default_factory=list)
    volumes: list[InspirationVolumeOption] = Field(default_factory=list)
    proposal: InspirationProposalRead | None = None
    stats: InspirationStatsRead


class InspirationVolumeGenerateResponse(BaseModel):
    proposal: InspirationProposalRead
    profile: InspirationProfileRead


class WritingGoalUpdate(BaseModel):
    daily_word_goal: int = Field(ge=100, le=100000)


class WritingGoalRead(BaseModel):
    project_id: str
    daily_word_goal: int
    updated_at: datetime


class WritingDayStats(BaseModel):
    date: str
    weekday: str
    words: int
    versions: int
    chapters: int
    goal_met: bool
    is_today: bool


class WritingStatsRead(BaseModel):
    project_id: str
    today: str
    daily_word_goal: int
    goal_customized: bool
    today_words: int
    today_versions: int
    today_chapters: int
    goal_met_today: bool
    remaining_today: int
    progress_percent: int
    streak_days: int
    streak_includes_today: bool
    writing_streak_days: int
    range_days: int
    range_start: str
    range_end: str
    range_total_words: int
    range_average_words: int
    range_active_days: int
    range_met_days: int
    range_versions: int
    range_chapters: int
    days: list[WritingDayStats]


class SettingRelationshipRead(BaseModel):
    id: str
    project_id: str
    source_id: str
    target_id: str
    source_name: str
    target_name: str
    source_category: str | None = None
    target_category: str | None = None
    relation_type: str
    description: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class MaterialItemCreate(BaseModel):
    kind: Literal["template", "sample"] = "template"
    stage: Literal["inspiration", "draft", "polish", "general", "sample"] = "draft"
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=30000)
    note: str = Field(default="", max_length=1000)
    tags: str = Field(default="", max_length=300)
    is_active: bool = False


class MaterialItemUpdate(BaseModel):
    kind: Literal["template", "sample"] | None = None
    stage: Literal["inspiration", "draft", "polish", "general", "sample"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=160)
    content: str | None = Field(default=None, min_length=1, max_length=30000)
    note: str | None = Field(default=None, max_length=1000)
    tags: str | None = Field(default=None, max_length=300)
    is_active: bool | None = None


class MaterialItemRead(BaseModel):
    id: str
    project_id: str
    kind: str
    kind_label: str
    stage: str
    stage_label: str
    title: str
    content: str
    note: str
    tags: str
    is_active: bool
    char_count: int
    variables_used: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class MaterialStageInfo(BaseModel):
    key: str
    label: str
    kind: str
    description: str


class MaterialStatsRead(BaseModel):
    total_count: int
    template_count: int
    sample_count: int
    active_count: int
    total_chars: int
    by_stage: dict[str, int] = Field(default_factory=dict)
    active_by_stage: dict[str, MaterialItemRead] = Field(default_factory=dict)


class MaterialLibraryRead(BaseModel):
    project_id: str
    items: list[MaterialItemRead] = Field(default_factory=list)
    stats: MaterialStatsRead
    stages: list[MaterialStageInfo] = Field(default_factory=list)
    variables: list[dict[str, str]] = Field(default_factory=list)


class ChapterPolishRequest(BaseModel):
    material_id: str | None = None
    instruction: str | None = Field(default=None, max_length=3000)


class ChapterPolishResponse(BaseModel):
    version: ChapterVersionRead
    content_md: str
    word_count: int
    material_title: str | None = None
    material_stage: str | None = None


class SubmissionProfileUpdate(BaseModel):
    pen_name: str | None = Field(default=None, max_length=120)
    contact: str | None = Field(default=None, max_length=300)
    target_platform: str | None = Field(default=None, max_length=200)
    genre_tags: str | None = Field(default=None, max_length=300)
    word_count_note: str | None = Field(default=None, max_length=200)
    completion_status: str | None = Field(default=None, max_length=100)
    selling_points: str | None = Field(default=None, max_length=8000)
    synopsis: str | None = Field(default=None, max_length=12000)
    outline_md: str | None = Field(default=None, max_length=50000)
    character_intro: str | None = Field(default=None, max_length=12000)
    author_intro: str | None = Field(default=None, max_length=4000)
    notes: str | None = Field(default=None, max_length=6000)
    ai_model_name: str | None = Field(default=None, max_length=120)
    ai_generated_at: datetime | None = None


class SubmissionProfileRead(BaseModel):
    project_id: str
    pen_name: str = ""
    contact: str = ""
    target_platform: str = ""
    genre_tags: str = ""
    word_count_note: str = ""
    completion_status: str = ""
    selling_points: str = ""
    synopsis: str = ""
    outline_md: str = ""
    character_intro: str = ""
    author_intro: str = ""
    notes: str = ""
    ai_model_name: str = ""
    ai_generated_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class SubmissionStatsRead(BaseModel):
    has_profile: bool
    has_outline: bool
    has_synopsis: bool
    has_selling_points: bool
    filled_field_count: int
    total_chars: int
    source_chapter_count: int
    written_chapter_count: int
    source_volume_count: int
    source_setting_count: int
    source_has_premise: bool


class SubmissionPayloadRead(BaseModel):
    project_id: str
    profile: SubmissionProfileRead
    stats: SubmissionStatsRead
    rendered_md: str


class SubmissionGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=2000)


class SubmissionGenerateResponse(BaseModel):
    outline_md: str
    model_name: str = ""
    prompt_version: str
    generated_at: str
    source_chapter_count: int = 0
    source_volume_count: int = 0
    source_setting_count: int = 0
