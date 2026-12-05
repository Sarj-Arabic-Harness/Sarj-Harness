"""One model-turn contract. Each wire adapter owns its native messages and history."""
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class TurnRequest:
    model: str
    instructions: str
    history: list
    tools: list
    max_output_tokens: int
    temperature: float | None
    reasoning_effort: str | None


@dataclass(frozen=True)
class ModelTurn:
    model: str | None
    usage: dict | None
    # Public items retain their native order, independent of provider continuation data.
    items: list
    replay: list
    stop_reason: str


@runtime_checkable
class ModelWire(Protocol):
    name: str
    capabilities: frozenset[str]

    def user_input(self, content: str) -> dict: ...
    def request(self, turn: TurnRequest) -> dict: ...
    def response(self, raw: dict) -> ModelTurn: ...
    def tool_result(self, call_id: str, content: str, *, is_error: bool = False) -> dict: ...
    def trace_request(self, packet: dict) -> dict: ...
    def trace_response(self, packet: dict) -> dict: ...
