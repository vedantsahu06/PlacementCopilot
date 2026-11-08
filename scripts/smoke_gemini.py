"""Verify Gemini credentials with one tiny generation."""

from __future__ import annotations

import asyncio
import json

from app.services.gemini import smoke_gemini


async def run() -> dict[str, str]:
    response = await smoke_gemini()
    return {"status": "ok", "response": response.strip()}


def main() -> None:
    print(json.dumps(asyncio.run(run()), indent=2))


if __name__ == "__main__":
    main()
