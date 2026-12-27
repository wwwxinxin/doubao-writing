from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from app.models import Chapter, FactEvent, utcnow
from app.services import fact_extraction_service, recap_service, review_service


async def digest_passed_chapter(
    session: Session,
    chapter: Chapter,
    *,
    reason: str = "passed",
) -> dict[str, Any]:
    """章节通过后自动沉淀前情：补齐章节回顾，并抽取候选事实。

    两条链路都是 best-effort：失败只记录在返回结果里，不影响“审稿已通过”和修复稿保存；
    已有人工回顾或已有事实时跳过，避免覆盖作者内容或重复消耗模型调用。
    """
    chapter_id = chapter.id
    chapter = session.get(Chapter, chapter_id)
    result: dict[str, Any] = {
        "chapter_id": chapter_id,
        "reason": reason,
        "recap": {"status": "skipped", "message": "章节不存在"},
        "facts": {"status": "skipped", "message": "章节不存在"},
        "errors": [],
    }
    if chapter is None:
        return result

    version = review_service.get_current_content_version(session, chapter)
    content = (version.content_md or "").strip() if version else ""
    if not content:
        result["recap"] = {"status": "skipped", "message": "当前没有正文版本"}
        result["facts"] = {"status": "skipped", "message": "当前没有正文版本"}
        return result

    # 1) 章节回顾：仅在作者尚未填写回顾时自动生成，避免覆盖人工内容。
    existing_recap = (chapter.recap or "").strip()
    if existing_recap:
        result["recap"] = {
            "status": "skipped",
            "message": "已有章节回顾，未覆盖",
            "chars": len(existing_recap),
        }
    else:
        try:
            generated = await recap_service.generate_recap_draft(chapter, content)
            recap_text = (generated.recap or "").strip()
            if not recap_text:
                raise RuntimeError("模型返回空回顾")
            chapter.recap = recap_text
            chapter.updated_at = utcnow()
            session.add(chapter)
            session.commit()
            session.refresh(chapter)
            result["recap"] = {
                "status": "saved",
                "chars": len(recap_text),
                "model_name": generated.model_name,
                "prompt_version": generated.prompt_version,
                "latency_ms": generated.latency_ms,
            }
        except Exception as exc:  # noqa: BLE001 - 自动沉淀失败不阻断通过
            session.rollback()
            result["recap"] = {"status": "failed", "error": str(exc)}
            result["errors"].append(f"章节回顾自动生成失败：{exc}")

    # 2) 候选事实：已有 proposed/confirmed 事实时跳过；只落 proposed，等待作者确认。
    chapter = session.get(Chapter, chapter_id)
    existing_facts = session.exec(
        select(FactEvent).where(
            FactEvent.chapter_id == chapter_id,
            FactEvent.status.in_(["proposed", "confirmed"]),
        )
    ).all()
    if existing_facts:
        result["facts"] = {
            "status": "skipped",
            "message": "本章已有事实记录，未重复抽取",
            "existing_count": len(existing_facts),
        }
    else:
        try:
            fact_result = await fact_extraction_service.extract_and_persist_chapter_facts(
                session, chapter
            )
            result["facts"] = {
                "status": "created",
                **fact_result,
            }
        except Exception as exc:  # noqa: BLE001 - 自动沉淀失败不阻断通过
            session.rollback()
            result["facts"] = {"status": "failed", "error": str(exc)}
            result["errors"].append(f"候选事实自动抽取失败：{exc}")

    result["ok"] = not result["errors"]
    return result