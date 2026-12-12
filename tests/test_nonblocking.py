"""Blocking work (parsing, embedding, Chroma) must not stall the event loop."""

import asyncio
import time
from typing import Any

import pytest

from app.schemas.retrieval import JDQuery, RetrievalResult, RetrieverKind
from app.services import career, workspace
from app.services.storage import MemoryWorkspaceStore
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT
from tests.file_factories import make_docx

BLOCK_SECONDS = 0.3


async def _ticks_while(coro: Any) -> tuple[Any, int]:
    """Run ``coro`` and count how often a 10 ms ticker got the loop meanwhile."""

    ticks = 0
    done = asyncio.Event()

    async def ticker() -> None:
        nonlocal ticks
        while not done.is_set():
            await asyncio.sleep(0.01)
            ticks += 1

    task = asyncio.create_task(ticker())
    try:
        result = await coro
    finally:
        done.set()
        await task
    return result, ticks


class _SlowRetriever:
    kind = RetrieverKind.LEXICAL

    def retrieve(self, query: JDQuery, *, owner: str = "public") -> RetrievalResult:
        time.sleep(BLOCK_SECONDS)  # stands in for a Gemini embedding + Chroma query
        return RetrievalResult(query=query, retriever=self.kind, results=[])


async def test_retrieval_runs_off_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(career, "get_jd_retriever", lambda: _SlowRetriever())
    result, ticks = await _ticks_while(career.retrieve_jds(JDQuery(text="backend", top_k=3)))
    assert result.results == []
    assert ticks >= 10  # the loop kept running for most of the 300 ms


async def test_resume_parsing_runs_off_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    real = workspace.parse_resume_with_text

    def slow_parse(*args: Any, **kwargs: Any) -> Any:
        time.sleep(BLOCK_SECONDS)
        return real(*args, **kwargs)

    monkeypatch.setattr(workspace, "parse_resume_with_text", slow_parse)
    bundle, ticks = await _ticks_while(
        workspace.ingest_resume(
            MemoryWorkspaceStore(), "r.docx", make_docx(RESUME_TEXT), DOCX_MIME, owner_id="u1"
        )
    )
    assert bundle.parse_version == 1
    assert ticks >= 10
