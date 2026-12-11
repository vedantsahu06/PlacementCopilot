"""Live smoke test for the supervisor agent with real providers.

Uses the configured storage (Mongo when reachable), the configured router (Gemini in
``auto``), and Gemini for correction drafting. It uploads the bundled sample resume,
runs an ATS request, then drafts a correction and rejects it so nothing is changed.

    uv run python -m scripts.smoke_agent
"""

import asyncio
import json
from pathlib import Path

from app.config import get_settings
from app.graph.runtime import build_agent_runtime
from app.schemas.agent import AgentResumeRequest, AgentRunRequest
from app.services import workspace
from app.services.storage import build_workspace_store

SAMPLE = Path(__file__).resolve().parent.parent / "web" / "public" / "sample-resume.pdf"


async def main() -> None:
    settings = get_settings()
    store = await build_workspace_store(settings)
    runtime = build_agent_runtime(settings, store)
    try:
        bundle = await workspace.ingest_resume(
            store, SAMPLE.name, SAMPLE.read_bytes(), "application/pdf"
        )
        resume_id = bundle.resume.resume_id
        ats = await runtime.start(
            AgentRunRequest(
                message="How does my resume do with ATS filters for backend jobs?",
                resume_id=resume_id,
            )
        )
        correction = await runtime.start(
            AgentRunRequest(
                message="Please change my location to Pune, India",
                resume_id=resume_id,
            )
        )
        rejected = None
        if correction.interrupt is not None:
            rejected = await runtime.resume(
                correction.thread_id, AgentResumeRequest(approved=False)
            )
        print(
            json.dumps(
                {
                    "storage": store.backend,
                    "checkpoints": runtime.checkpoint_backend,
                    "router": runtime.router_backend,
                    "ats": {"status": ats.status, "intent": ats.intent, "msg": ats.message},
                    "correction": {
                        "status": correction.status,
                        "intent": correction.intent,
                        "diff": correction.interrupt.diff if correction.interrupt else None,
                    },
                    "after_reject": rejected.status if rejected else None,
                },
                indent=2,
                default=str,
            )
        )
    finally:
        runtime.close()
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
