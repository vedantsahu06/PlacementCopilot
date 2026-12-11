"""Evaluate JD retrieval against a labelled query set.

Each query has an expected role family. We report, per retriever:
  * hit@1        - the top result is from the expected family
  * precision@k  - share of the top-k results from the expected family
  * MRR          - reciprocal rank of the first result from the expected family

No metadata filter is applied, so the retriever must find the family from meaning.

    uv run python -m scripts.eval_retrieval            # lexical + semantic
    uv run python -m scripts.eval_retrieval --lexical-only
"""

import argparse
import json
from pathlib import Path

from app.intelligence.jd.retrieval import ChromaJDRetriever, JDRetriever, LexicalJDRetriever
from app.schemas.retrieval import JDQuery
from app.services import catalog

QUERIES = Path(__file__).resolve().parent.parent / "data" / "eval" / "retrieval_queries.jsonl"


def load_queries(path: Path = QUERIES) -> list[dict[str, str]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def evaluate(retriever: JDRetriever, queries: list[dict[str, str]], k: int = 5) -> dict:
    hits = precision = mrr = 0.0
    misses: list[str] = []
    for item in queries:
        result = retriever.retrieve(JDQuery(text=item["query"], top_k=k))
        families = [jd.role_family.value for jd in result.results]
        expected = item["role_family"]
        hits += bool(families) and families[0] == expected
        precision += sum(f == expected for f in families) / k
        rank = next((i + 1 for i, f in enumerate(families) if f == expected), None)
        mrr += 1 / rank if rank else 0.0
        if not families or families[0] != expected:
            misses.append(f"{item['query']!r}: expected {expected}, got {families[:3]}")
    n = len(queries)
    return {
        "queries": n,
        "hit@1": round(hits / n, 3),
        f"precision@{k}": round(precision / n, 3),
        "mrr": round(mrr / n, 3),
        "misses": misses,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lexical-only", action="store_true")
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args(argv)

    corpus = catalog.corpus_entries()
    queries = load_queries()
    report = {"lexical": evaluate(LexicalJDRetriever(corpus), queries, args.k)}
    if not args.lexical_only:
        from app.services.retrieval import get_embedder, get_jd_collection

        semantic = ChromaJDRetriever(get_jd_collection(), get_embedder(), corpus)
        report["semantic"] = evaluate(semantic, queries, args.k)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
