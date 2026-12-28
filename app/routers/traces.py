from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, desc, select

from app.database import get_session
from app.models import ModelTrace, Project

router = APIRouter()

AGENT_LABELS = {
    "outline_agent": "大纲智能体",
    "l2_agent": "L2 卷纲智能体",
    "chapter_plan_agent": "章节规划智能体",
    "blueprint_agent": "施工蓝图智能体",
    "draft_agent": "正文生成智能体",
    "review_agent": "审稿智能体",
    "fix_agent": "修复智能体",
    "fact_agent": "事实提取智能体",
    "recap_agent": "章节回顾智能体",
    "reverse_analysis_agent": "AI 拆书智能体",
}


def _trace_to_dict(trace: ModelTrace) -> dict[str, Any]:
    return {
        "id": trace.id,
        "agent_name": trace.agent_name,
        "agent_label": AGENT_LABELS.get(trace.agent_name, trace.agent_name),
        "prompt_version": trace.prompt_version,
        "model_name": trace.model_name or "",
        "status": trace.status,
        "latency_ms": trace.latency_ms,
        "input_tokens": trace.input_tokens,
        "output_tokens": trace.output_tokens,
        "error_message": trace.error_message,
        "chapter_id": trace.chapter_id,
        "job_id": trace.job_id,
        "response_chars": len(trace.response_json or ""),
        "created_at": trace.created_at.isoformat() if trace.created_at else "",
    }


@router.get("/projects/{project_id}/model-traces")
def list_model_traces(
    project_id: str,
    chapter_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
):
    """返回项目最近的模型调用记录，供界面查看耗时、用量与失败原因。"""
    if session.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    statement = select(ModelTrace).where(ModelTrace.project_id == project_id)
    if chapter_id:
        statement = statement.where(ModelTrace.chapter_id == chapter_id)
    if status:
        statement = statement.where(ModelTrace.status == status)
    statement = statement.order_by(desc(ModelTrace.created_at)).limit(limit)
    traces = list(session.exec(statement).all())

    items = [_trace_to_dict(trace) for trace in traces]
    total_input = sum(item["input_tokens"] or 0 for item in items)
    total_output = sum(item["output_tokens"] or 0 for item in items)
    latencies = [item["latency_ms"] for item in items if item["latency_ms"] is not None]
    return {
        "items": items,
        "summary": {
            "total": len(items),
            "success": sum(1 for item in items if item["status"] == "success"),
            "failed": sum(1 for item in items if item["status"] == "failed"),
            "other": sum(1 for item in items if item["status"] not in ("success", "failed")),
            "total_input_tokens": total_input,
            "total_output_tokens": total_output,
            "avg_latency_ms": int(sum(latencies) / len(latencies)) if latencies else None,
        },
    }