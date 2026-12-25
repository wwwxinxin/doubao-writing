from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from app.services.generation_control import CancelToken


TERMINAL_EVENTS = {"done", "cancelled", "error"}
FINISHED_SESSION_TTL_SECONDS = 600


@dataclass
class GenerationSession:
    chapter_id: str
    job_id: str
    operation: str
    cancel_token: CancelToken
    status: str = "running"
    content: str = ""
    control_events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    terminal_event: tuple[str, dict[str, Any]] | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    subscribers: set[asyncio.Queue[tuple[str, dict[str, Any]]]] = field(
        default_factory=set
    )
    task: asyncio.Task[None] | None = None
    event_sink: Callable[[str, dict[str, Any]], None] | None = None

    @property
    def is_terminal(self) -> bool:
        return self.terminal_event is not None

    def append_content(self, text: str) -> None:
        if text:
            self.content += text

    def reset_content(self) -> None:
        self.content = ""

    def replay_events(self) -> list[tuple[str, dict[str, Any]]]:
        events: list[tuple[str, dict[str, Any]]] = [
            (
                "start",
                {
                    "chapter_id": self.chapter_id,
                    "job_id": self.job_id,
                    "operation": self.operation,
                    "replay": True,
                },
            )
        ]
        events.extend(self.control_events)
        if self.content:
            events.append(("snapshot", {"text": self.content}))
        if self.terminal_event is not None:
            event_name, data = self.terminal_event
            events.append((event_name, data))
        return events

    def subscribe(self) -> asyncio.Queue[tuple[str, dict[str, Any]]]:
        queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()
        for event in self.replay_events():
            queue.put_nowait(event)
        self.subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[tuple[str, dict[str, Any]]]) -> None:
        self.subscribers.discard(queue)

    def publish(self, event_name: str, data: dict[str, Any]) -> None:
        if event_name == "fix_start":
            # 自动修复每一轮都会生成完整稿件；晚接入者只应回放当前轮快照。
            self.reset_content()

        if event_name in TERMINAL_EVENTS and self.terminal_event is None:
            status_map = {
                "done": "succeeded",
                "cancelled": "cancelled",
                "error": "failed",
            }
            self.status = status_map[event_name]
            self.finished_at = datetime.now(timezone.utc)
            self.terminal_event = (event_name, data)
        elif event_name not in {"start", "delta"}:
            self.control_events.append((event_name, data))

        if event_name != "delta" and self.event_sink is not None:
            self.event_sink(event_name, data)

        for queue in list(self.subscribers):
            try:
                queue.put_nowait((event_name, data))
            except asyncio.QueueFull:
                # 当前队列未设置上限；保留防御分支，避免慢客户端影响生成任务。
                self.subscribers.discard(queue)


class GenerationHub:
    """单进程内的流式生成会话注册表。

    生成协程由后台 Task 持有，SSE 连接断开只取消订阅，不取消模型请求；
    服务重启后内存会话消失，遗留 Job 仍由启动恢复逻辑标记为中断。
    """

    def __init__(self) -> None:
        self._sessions: dict[str, GenerationSession] = {}

    def create(
        self,
        *,
        chapter_id: str,
        job_id: str,
        operation: str,
        cancel_token: CancelToken,
        event_sink: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> GenerationSession:
        self.cleanup_finished()
        session = GenerationSession(
            chapter_id=chapter_id,
            job_id=job_id,
            operation=operation,
            cancel_token=cancel_token,
            event_sink=event_sink,
        )
        self._sessions[chapter_id] = session
        return session

    def get(self, chapter_id: str) -> GenerationSession | None:
        self.cleanup_finished()
        return self._sessions.get(chapter_id)

    def get_active(self, chapter_id: str) -> GenerationSession | None:
        self.cleanup_finished()
        session = self._sessions.get(chapter_id)
        if session is None or session.is_terminal:
            return None
        return session

    def remove(self, chapter_id: str) -> None:
        self._sessions.pop(chapter_id, None)

    def cleanup_finished(self) -> None:
        now = datetime.now(timezone.utc)
        expired: list[str] = []
        for chapter_id, session in self._sessions.items():
            if session.finished_at is None:
                continue
            age = (now - session.finished_at).total_seconds()
            if age >= FINISHED_SESSION_TTL_SECONDS:
                expired.append(chapter_id)
        for chapter_id in expired:
            self._sessions.pop(chapter_id, None)


generation_hub = GenerationHub()
