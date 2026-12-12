"""Score the resume parser against the labelled synthetic corpus.

    uv run python -m scripts.bench_parser

Offline and deterministic: no LLM, no network. The corpus lives in
tests/parser_bench/cases.py; add a case there whenever a real resume parses badly.
"""

import logging

from tests.parser_bench.scoring import run_benchmark


def main() -> None:
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    results = run_benchmark()
    print("| Case | Layout | Checks | Confidence | Warnings | Failed |")
    print("|---|---|---|---|---|---|")
    for r in results:
        confidence = "-" if r.confidence is None else f"{r.confidence:.2f}"
        warnings = ", ".join(r.warnings) or (r.error or "-")
        failed = ", ".join(r.failures()) or "-"
        print(
            f"| {r.case.case_id} | {r.case.layout} | {r.passed}/{r.total} | {confidence} "
            f"| {warnings} | {failed} |"
        )
    passed = sum(r.passed for r in results)
    total = sum(r.total for r in results)
    perfect = sum(r.passed == r.total for r in results)
    print(
        f"\nField accuracy: {passed}/{total} ({passed / total:.1%}); "
        f"cases fully correct: {perfect}/{len(results)}"
    )


if __name__ == "__main__":
    main()
