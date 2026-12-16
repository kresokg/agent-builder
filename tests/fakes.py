"""A scripted stand-in for the API client, so the loop can be tested offline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class _Block:
    def model_dump(self, exclude_none: bool = True) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None or not exclude_none}


@dataclass
class Text(_Block):
    text: str
    type: str = "text"


@dataclass
class ToolUse(_Block):
    name: str
    input: dict[str, Any]
    id: str = "toolu_1"
    type: str = "tool_use"


@dataclass
class Usage(_Block):
    input_tokens: int = 1000
    output_tokens: int = 200
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass
class Response:
    content: list[Any]
    stop_reason: str
    usage: Usage = field(default_factory=Usage)
    model: str = "claude-opus-5-5"


class FakeClient:
    def __init__(self, responses: list[Response]):
        self._responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.beta = self
        self.messages = self

    async def create(self, **kwargs: Any) -> Response:
        # Snapshot messages: the engine mutates the list after the call.
        self.requests.append({**kwargs, "messages": [dict(m) for m in kwargs["messages"]]})
        if not self._responses:
            raise AssertionError("FakeClient ran out of scripted responses")
        return self._responses.pop(0)
