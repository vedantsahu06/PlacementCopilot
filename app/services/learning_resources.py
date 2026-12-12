"""Curated learning resources per skill (official documentation and free tutorials).

Links come only from the reviewed file data/resources/learning_resources.json, never
from the LLM, so a roadmap can never point at an invented or malicious URL.
"""

import json
from functools import lru_cache
from pathlib import Path

from app.schemas.career import LearningResource

RESOURCES_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "resources" / "learning_resources.json"
)


@lru_cache(maxsize=1)
def load_resources() -> dict[str, list[LearningResource]]:
    payload = json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))
    return {
        skill_id: [LearningResource.model_validate(item) for item in items]
        for skill_id, items in payload["resources"].items()
    }


def resources_for(skill_id: str) -> list[LearningResource]:
    return list(load_resources().get(skill_id, []))
