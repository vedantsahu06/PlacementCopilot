"""Tool-selection accuracy of the copilot's top-level agent (first decision only).

Each case is one user message with the acceptable first tool call ("none" means the
agent should answer directly without tools). Uses the production tool list and system
prompt via ``supervisor_setup``; no tools are executed and nothing is stored. Costs one
model call per case.

    uv run python -m scripts.eval_copilot_routing [--mode multi|single] [--model NAME]
"""

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage

from app.config import get_settings
from app.copilot.agents import supervisor_setup
from app.services.gemini import get_chat_model

EVAL_DIR = Path(__file__).resolve().parent.parent / "data" / "eval"
SESSION = (
    "\n\nSession:\n- A resume is selected; resume tools operate on it.\n"
    "- User profile: No saved preferences yet."
)


async def main(mode: str, model_name: str, delay: float, cases_file: Path) -> int:
    model = get_chat_model(model=model_name, temperature=0.0, max_output_tokens=1024)
    tools, base = supervisor_setup(mode, lambda role: model)  # type: ignore[arg-type]
    bound = model.bind_tools(tools)
    cases = [
        json.loads(line) for line in cases_file.read_text(encoding="utf-8").splitlines() if line
    ]
    correct = 0
    confusion: Counter[tuple[str, str]] = Counter()
    for case in cases:
        reply = await bound.ainvoke(
            [SystemMessage(content=base + SESSION), HumanMessage(content=case["message"])]
        )
        chosen = reply.tool_calls[0]["name"] if reply.tool_calls else "none"
        ok = chosen in case["expected"]
        correct += ok
        if not ok:
            confusion[(case["expected"][0], chosen)] += 1
        print(f"{'ok ' if ok else 'BAD'} {case['id']} expected={case['expected']} got={chosen}")
        await asyncio.sleep(delay)  # stay under free-tier per-minute limits
    print(
        f"\nmode={mode} model={model_name} accuracy={correct}/{len(cases)} "
        f"({100 * correct / len(cases):.0f}%)"
    )
    for (expected, got), count in confusion.most_common():
        print(f"  {expected} -> {got}: {count}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    settings = get_settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["multi", "single"], default="multi")
    parser.add_argument("--model", default=settings.copilot_model or settings.gemini_lite_model)
    parser.add_argument("--delay", type=float, default=4.0)
    parser.add_argument(
        "--cases",
        default="copilot_routing.jsonl",
        help="file in data/eval (copilot_routing_holdout.jsonl was never used for tuning)",
    )
    args = parser.parse_args()
    started = time.perf_counter()
    code = asyncio.run(main(args.mode, args.model, args.delay, EVAL_DIR / args.cases))
    print(f"elapsed {time.perf_counter() - started:.0f}s")
    raise SystemExit(code)
