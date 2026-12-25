from __future__ import annotations

import asyncio

_cancel_events: dict[str, asyncio.Event] = {}


def register(job_id: str) -> asyncio.Event:
    event = asyncio.Event()
    _cancel_events[job_id] = event
    return event


def request_cancel(job_id: str) -> bool:
    event = _cancel_events.get(job_id)
    if event is None:
        return False
    event.set()
    return True


def unregister(job_id: str) -> None:
    _cancel_events.pop(job_id, None)
