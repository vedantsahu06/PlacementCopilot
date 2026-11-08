"""Throwaway graph that proves checkpoint + human-in-the-loop resume works.

This is deliberately not part of the product graph. It exists so Phase 0 can
verify the checkpointer before any feature code depends on it.
"""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class SpikeState(TypedDict, total=False):
    topic: str
    draft: str
    approved: bool
    stage: str


def draft_node(state: SpikeState) -> dict[str, Any]:
    return {
        "draft": f"Career plan draft for: {state['topic']}",
        "stage": "awaiting_approval",
    }


def approval_node(state: SpikeState) -> dict[str, Any]:
    decision = interrupt(
        {
            "question": "Approve this draft before finalizing?",
            "draft": state["draft"],
            "stage": state["stage"],
        }
    )
    approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
    return {
        "approved": approved,
        "stage": "approved" if approved else "rejected",
    }


def finalize_node(state: SpikeState) -> dict[str, Any]:
    draft = state["draft"]
    if state.get("approved"):
        draft = f"{draft} [approved]"
    return {"draft": draft, "stage": "done"}


def build_spike_graph(checkpointer: BaseCheckpointSaver | None = None):
    builder = StateGraph(SpikeState)
    builder.add_node("draft", draft_node)
    builder.add_node("approval", approval_node)
    builder.add_node("finalize", finalize_node)

    builder.add_edge(START, "draft")
    builder.add_edge("draft", "approval")
    builder.add_edge("approval", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)


def run_spike(
    checkpointer: BaseCheckpointSaver | None = None,
    *,
    thread_id: str = "phase0-spike",
) -> dict[str, Any]:
    """Run draft -> interrupt -> resume -> finalize and validate the result."""

    checkpointer = checkpointer or InMemorySaver()
    graph = build_spike_graph(checkpointer)
    config = {"configurable": {"thread_id": thread_id}}

    interrupted = graph.invoke({"topic": "backend engineer"}, config)
    pending = interrupted.get("__interrupt__")
    if not pending:
        raise RuntimeError("expected the graph to interrupt after drafting")

    resumed = graph.invoke(Command(resume={"approved": True}), config)
    if not resumed.get("approved") or resumed.get("stage") != "done":
        raise RuntimeError(f"resume did not finalize the graph: {resumed!r}")

    history = list(graph.get_state_history(config))
    if len(history) < 2:
        raise RuntimeError("expected multiple checkpoints in thread history")

    return {
        "thread_id": thread_id,
        "interrupted": True,
        "interrupt": pending[0].value if pending else None,
        "final_state": resumed,
        "checkpoints": len(history),
    }
