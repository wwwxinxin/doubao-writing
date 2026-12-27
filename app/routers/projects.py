from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlmodel import Session, func, select

from app.database import get_session
from app.models import Chapter, Project, Volume
from app.schemas import (
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    ReviewConfigRead,
    ReviewConfigUpdate,
    ReverseAnalysisReportRead,
    ReverseAnalysisReportSummary,
    ReverseAnalysisReportUpdate,
    ReverseAnalysisResponse,
)
from app.services import (
    export_service,
    import_service,
    manuscript_import_service,
    review_config_service,
    reverse_analysis_service,
    search_service,
)

router = APIRouter()


@router.get("", response_model=list[ProjectRead])
def list_projects(session: Session = Depends(get_session)):
    statement = select(Project).order_by(Project.updated_at.desc())
    projects = session.exec(statement).all()

    chapter_stats = session.exec(
        select(
            Chapter.project_id,
            func.count(Chapter.id),
            func.coalesce(func.sum(Chapter.word_count), 0),
        ).group_by(Chapter.project_id)
    ).all()
    chapter_map = {
        project_id: (int(chapter_count or 0), int(total_words or 0))
        for project_id, chapter_count, total_words in chapter_stats
    }
    volume_stats = session.exec(
        select(Volume.project_id, func.count(Volume.id)).group_by(Volume.project_id)
    ).all()
    volume_map = {project_id: int(count or 0) for project_id, count in volume_stats}

    result: list[ProjectRead] = []
    for project in projects:
        chapter_count, total_words = chapter_map.get(project.id, (0, 0))
        item = ProjectRead.model_validate(project)
        item.chapter_count = chapter_count
        item.total_words = total_words
        item.volume_count = volume_map.get(project.id, 0)
        result.append(item)
    return result


@router.post("", response_model=ProjectRead, status_code=201)
def create_project(
    payload: ProjectCreate,
    session: Session = Depends(get_session),
):
    project = Project(**payload.model_dump())
    session.add(project)
    session.commit()
    session.refresh(project)
    return project


@router.post("/import", status_code=201)
async def import_project(
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    if not file.filename.lower().endswith(".json"):
        raise HTTPException(status_code=400, detail="请选择 JSON 备份文件")

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="备份文件为空")

    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="备份文件不是有效的 UTF-8 JSON") from exc

    try:
        result = import_service.import_full_export(session, payload)
    except import_service.BackupImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    project = result["project"]
    return {
        "project": ProjectRead.model_validate(project).model_dump(mode="json"),
        "counts": result["counts"],
    }


def _validate_manuscript_upload(filename: str, raw: bytes) -> str:
    safe_filename = filename or "稿件.txt"
    if not safe_filename.lower().endswith((".md", ".markdown", ".txt")):
        raise HTTPException(status_code=400, detail="请选择 Markdown 或 TXT 稿件文件")
    if not raw:
        raise HTTPException(status_code=400, detail="稿件文件为空")
    if len(raw) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="稿件文件不能超过 50MB")
    return safe_filename


@router.post("/{project_id}/manuscript/preview")
async def preview_manuscript(
    project_id: str,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    raw = await file.read()
    filename = _validate_manuscript_upload(file.filename or "稿件.txt", raw)
    try:
        preview = manuscript_import_service.build_preview(raw, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    max_no = session.exec(
        select(func.max(Chapter.chapter_no)).where(Chapter.project_id == project_id)
    ).first()
    preview["start_chapter_no"] = (max_no or 0) + 1
    return preview


@router.post("/{project_id}/manuscript/import", status_code=201)
async def import_manuscript(
    project_id: str,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    raw = await file.read()
    filename = _validate_manuscript_upload(file.filename or "稿件.txt", raw)

    try:
        result = manuscript_import_service.import_manuscript(
            session,
            project_id=project_id,
            raw=raw,
            filename=filename,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return result


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: str, session: Session = Depends(get_session)):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.get("/{project_id}/review-config", response_model=ReviewConfigRead)
def get_review_config(project_id: str, session: Session = Depends(get_session)):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return {
        "categories": review_config_service.REVIEW_CATEGORIES,
        "severity_levels": review_config_service.REVIEW_SEVERITY_LEVELS,
        "templates": review_config_service.list_templates(),
        "config": review_config_service.get_review_config(project),
    }


@router.put("/{project_id}/review-config", response_model=ReviewConfigRead)
def update_review_config(
    project_id: str,
    payload: ReviewConfigUpdate,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    config = review_config_service.update_project_review_config(
        session, project, payload.model_dump(exclude_unset=True)
    )
    return {
        "categories": review_config_service.REVIEW_CATEGORIES,
        "severity_levels": review_config_service.REVIEW_SEVERITY_LEVELS,
        "templates": review_config_service.list_templates(),
        "config": config,
    }


@router.get("/{project_id}/search")
async def search_project_content(
    project_id: str,
    q: str = Query(..., min_length=1, max_length=200),
    scope: str = Query("current", pattern="^(current|versions)$"),
    mode: Literal["keyword", "semantic"] = Query("keyword"),
    limit: int = Query(20, ge=1, le=100),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    if mode == "semantic":
        return await search_service.search_project_content_semantic(
            session,
            project,
            q,
            scope=scope,
            limit=limit,
        )
    return search_service.search_project_content(
        session,
        project_id,
        q,
        scope=scope,
        limit=limit,
    )


@router.get("/{project_id}/export")
def export_project(
    project_id: str,
    format: str = Query("json", pattern="^(json|markdown|md)$"),
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    if format == "json":
        content = export_service.encode_json_export(
            export_service.build_full_export(session, project)
        )
        media_type = "application/json; charset=utf-8"
        extension = "json"
    else:
        content = export_service.build_markdown_export(session, project)
        media_type = "text/markdown; charset=utf-8"
        extension = "md"

    filename = export_service.safe_export_filename(project.title, extension)
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": disposition},
    )


@router.get("/{project_id}/reverse-analysis/export")
def export_reverse_analysis(
    project_id: str,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    content = export_service.build_reverse_analysis_markdown(session, project)
    filename = export_service.safe_export_filename(
        f"{project.title}_反向拆书资料包", "md"
    )
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": disposition},
    )


@router.post(
    "/{project_id}/reverse-analysis/generate",
    response_model=ReverseAnalysisResponse,
)
async def generate_reverse_analysis(
    project_id: str,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    try:
        return await reverse_analysis_service.generate_reverse_analysis(session, project)
    except reverse_analysis_service.ReverseAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get(
    "/{project_id}/reverse-analysis/reports",
    response_model=list[ReverseAnalysisReportSummary],
)
def list_reverse_analysis_reports(
    project_id: str,
    session: Session = Depends(get_session),
):
    if not session.get(Project, project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    reports = reverse_analysis_service.list_reports(session, project_id)
    return [
        reverse_analysis_service.report_to_dict(report, include_content=False)
        for report in reports
    ]


@router.get(
    "/{project_id}/reverse-analysis/reports/{report_id}",
    response_model=ReverseAnalysisReportRead,
)
def get_reverse_analysis_report(
    project_id: str,
    report_id: str,
    session: Session = Depends(get_session),
):
    if not session.get(Project, project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    report = reverse_analysis_service.get_report(session, project_id, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="拆书报告不存在")
    return reverse_analysis_service.report_to_dict(report)


@router.patch(
    "/{project_id}/reverse-analysis/reports/{report_id}",
    response_model=ReverseAnalysisReportRead,
)
def rename_reverse_analysis_report(
    project_id: str,
    report_id: str,
    payload: ReverseAnalysisReportUpdate,
    session: Session = Depends(get_session),
):
    if not session.get(Project, project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    report = reverse_analysis_service.get_report(session, project_id, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="拆书报告不存在")
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="报告名称不能为空")
    report = reverse_analysis_service.rename_report(session, report, title)
    return reverse_analysis_service.report_to_dict(report)


@router.delete(
    "/{project_id}/reverse-analysis/reports/{report_id}",
    status_code=204,
)
def delete_reverse_analysis_report(
    project_id: str,
    report_id: str,
    session: Session = Depends(get_session),
):
    if not session.get(Project, project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    report = reverse_analysis_service.get_report(session, project_id, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="拆书报告不存在")
    reverse_analysis_service.delete_report(session, report)
    return Response(status_code=204)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    session: Session = Depends(get_session),
):
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(project, key, value)
    project.updated_at = datetime.now(timezone.utc)

    session.add(project)
    session.commit()
    session.refresh(project)
    return project
