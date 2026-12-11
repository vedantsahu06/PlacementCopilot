"""Scripted LLM for generator tests. Never touches the network."""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel


class FakeLLM:
    """Returns a scripted object per schema; records every prompt."""

    def __init__(self, responses: dict[type[BaseModel], Any]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, str, str]] = []

    async def generate(self, schema: type[BaseModel], system: str, user: str) -> Any:
        self.calls.append((schema.__name__, system, user))
        response = self.responses[schema]
        if isinstance(response, Exception):
            raise response
        if callable(response) and not isinstance(response, BaseModel):
            return response(user)
        return response


def respond(fn: Callable[[str], Any]) -> Callable[[str], Any]:
    return fn
