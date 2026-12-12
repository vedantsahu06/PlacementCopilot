"""Live multi-turn copilot conversation with real Gemini and the configured storage.

Covers delegation, a roadmap, a mock interview answer, a drafted improvement, and an
approval that is rejected (so the stored resume is not changed).

    uv run python -m scripts.smoke_copilot
"""

import argparse
import asyncio
import sys
import time
from pathlib import Path

from app.config import get_settings
from app.copilot.runtime import build_copilot_runtime
from app.intelligence.generation.llm import GeminiStructuredLLM
from app.schemas.copilot import (
    ApprovalDecision,
    CopilotChatRequest,
    CopilotResumeRequest,
    CopilotTurn,
)
from app.services import workspace
from app.services.storage import build_workspace_store

SAMPLE = Path(__file__).resolve().parent.parent / "web" / "public" / "sample-resume.pdf"
OWNER = "smoke_user"


def show(label: str, turn: CopilotTurn, seconds: float) -> None:
    steps = [f"{s.tool}{s.specialist_steps or ''}" for s in turn.trace]
    print(f"\n=== {label} [{turn.status.value}, {seconds:.1f}s]")
    print("trace:", steps)
    print("artifacts:", turn.artifacts)
    if turn.pending_approvals:
        print("pending:", [(p.tool, p.args) for p in turn.pending_approvals])
    print(turn.message[:900])


async def main(turns: int) -> None:
    settings = get_settings()
    store = await build_workspace_store(settings)
    runtime = build_copilot_runtime(settings, store, GeminiStructuredLLM())
    try:
        bundle = await workspace.ingest_resume(
            store, SAMPLE.name, SAMPLE.read_bytes(), "application/pdf", owner_id=OWNER
        )
        thread = None

        async def say(label: str, text: str, resume_id: str | None = None) -> CopilotTurn:
            nonlocal thread
            started = time.perf_counter()
            turn = await runtime.chat(
                CopilotChatRequest(message=text, thread_id=thread, resume_id=resume_id), OWNER
            )
            thread = turn.thread_id
            show(label, turn, time.perf_counter() - started)
            return turn

        print("storage:", store.backend, "mode:", runtime.mode)
        await say(
            "analyze",
            "Analyze my resume for backend roles. I'm targeting junior positions.",
            bundle.resume.resume_id,
        )
        if turns <= 1:
            return
        await say("learn", "What should I learn next? I have 6 weeks and about 8 hours a week.")
        await say("interview", "Ask me one interview question about PostgreSQL.")
        await say(
            "answer",
            "An index is a B-tree on the column, so lookups are O(log n) instead of a full "
            "scan. It speeds reads but slows writes and uses extra storage.",
        )
        await say("improve", "Improve my project descriptions.")
        apply = await say("apply", "Apply all of those rewrites to my resume.")
        if apply.pending_approvals:
            started = time.perf_counter()
            done = await runtime.resume(
                thread or "",
                CopilotResumeRequest(
                    decisions=[
                        ApprovalDecision(
                            interrupt_id=p.interrupt_id,
                            decision="reject",
                            message="Not now, I want to edit them myself.",
                        )
                        for p in apply.pending_approvals
                    ]
                ),
                OWNER,
            )
            show("after reject", done, time.perf_counter() - started)
        after = await workspace.get_resume_bundle(store, bundle.resume.resume_id, owner_id=OWNER)
        print("\nresume parse version after reject:", after.parse_version)
        print("memory:", (await runtime.memory.get(OWNER)).prompt_summary())
    finally:
        runtime.close()
        await store.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=int, default=6)
    asyncio.run(main(parser.parse_args().turns))
