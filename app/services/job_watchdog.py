from __future__ import annotations

import asyncio
import logging

from sqlmodel import Session

from app.database import engine
from app.services import job_service

logger = logging.getLogger(__name__)


async def run_job_watchdog() -> None:
    """轻量后台卡死监测：定时续租活跃任务并回收孤儿任务。"""
    while True:
        try:
            with Session(engine) as session:
                result = job_service.reap_stale_jobs(session)
                if result.get("reaped"):
                    logger.warning("回收了 %s 个超时/卡死任务", result["reaped"])
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 兜底循环不能因单次异常退出
            logger.exception("任务兜底监控执行失败")
        await asyncio.sleep(job_service.WATCHDOG_INTERVAL_SECONDS)