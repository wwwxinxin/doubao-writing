from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.llm.gateway import LLMGateway


@dataclass
class AgentResult:
    content: str
    structured: dict[str, Any] | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    prompt_version: str = "v1"


class BaseAgent:
    name: str = "base"
    prompt_version: str = "v1"

    def __init__(self, llm: LLMGateway) -> None:
        self.llm = llm
