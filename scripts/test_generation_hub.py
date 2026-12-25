from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.generation_control import CancelToken
from app.services.generation_hub import (
    FINISHED_SESSION_TTL_SECONDS,
    GenerationHub,
)


async def main() -> None:
    hub = GenerationHub()
    token = CancelToken(
        chapter_id="chapter-test",
        operation="draft",
        created_at=datetime.now(timezone.utc),
    )
    session = hub.create(
        chapter_id="chapter-test",
        job_id="job-test",
        operation="draft",
        cancel_token=token,
    )

    queue = session.subscribe()
    event_name, data = await queue.get()
    assert event_name == "start"
    assert data["job_id"] == "job-test"

    async def background_generation() -> None:
        await asyncio.sleep(3600)

    background_task = asyncio.create_task(background_generation())
    session.task = background_task

    session.append_content("第一段")
    session.publish("delta", {"text": "第一段"})
    event_name, data = await queue.get()
    assert event_name == "delta"
    assert data["text"] == "第一段"

    # SSE 连接关闭只移除订阅者，不能取消后台生成任务。
    session.unsubscribe(queue)
    await asyncio.sleep(0)
    assert not background_task.done()
    background_task.cancel()
    try:
        await background_task
    except asyncio.CancelledError:
        pass

    session.publish("review", {"score": 72})
    session.publish("fix_start", {"fix_round": 1})
    assert session.content == ""
    session.append_content("修复稿")
    done_data = {"version_id": "v1", "version_no": 1, "word_count": 3}
    session.publish("done", done_data)

    assert session.is_terminal
    assert session.status == "succeeded"
    assert hub.get_active("chapter-test") is None
    assert hub.get("chapter-test") is session

    replay_queue = session.subscribe()
    replayed = []
    while True:
        event_name, data = replay_queue.get_nowait()
        replayed.append((event_name, data))
        if event_name == "done":
            break

    assert [name for name, _ in replayed] == [
        "start",
        "review",
        "fix_start",
        "snapshot",
        "done",
    ]
    snapshot = next(data for name, data in replayed if name == "snapshot")
    assert snapshot["text"] == "修复稿"
    done_event = next(data for name, data in replayed if name == "done")
    assert done_event == done_data

    # 终态会话超过 TTL 后由查询清理，避免长期占用内存。
    session.finished_at = datetime.now(timezone.utc) - timedelta(
        seconds=FINISHED_SESSION_TTL_SECONDS + 1
    )
    assert hub.get("chapter-test") is None

    print("GENERATION_HUB_OK")


if __name__ == "__main__":
    asyncio.run(main())
