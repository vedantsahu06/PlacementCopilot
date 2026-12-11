"""A scripted tool-calling chat model for agent tests."""

from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

Step = AIMessage | Callable[[list[BaseMessage]], AIMessage]


class ScriptedChatModel(BaseChatModel):
    """Plays back AIMessages in order and records the prompts it receives."""

    script: list[Any] = Field(default_factory=list)
    received: list[list[BaseMessage]] = Field(default_factory=list)
    repeat_last: bool = False

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedChatModel":
        return self

    def _generate(
        self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kw: Any
    ) -> ChatResult:
        self.received.append(list(messages))
        if not self.script:
            raise AssertionError("ScriptedChatModel ran out of scripted responses")
        step = self.script[0] if self.repeat_last and len(self.script) == 1 else self.script.pop(0)
        message = step(messages) if callable(step) else step
        return ChatResult(generations=[ChatGeneration(message=message)])


_counter = {"n": 0}


def call(name: str, **args: Any) -> AIMessage:
    _counter["n"] += 1
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": f"call_{_counter['n']}"}]
    )


def say(text: str) -> AIMessage:
    return AIMessage(content=text)
