"""Regression guard for the parser benchmark (see scripts/bench_parser.py)."""

import pytest

from tests.parser_bench.cases import CASES
from tests.parser_bench.scoring import score_case


@pytest.mark.parametrize("case", CASES, ids=[case.case_id for case in CASES])
def test_benchmark_case(case) -> None:
    result = score_case(case)
    assert not result.failures(), f"{case.case_id}: {result.failures()} ({case.notes})"
