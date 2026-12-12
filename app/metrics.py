"""In-process metrics in the Prometheus text format.

Deliberately dependency-free and small: counters and duration summaries with a fixed,
low-cardinality label set (route templates, never raw paths or user IDs). Counts are
per process; with several workers, scrape each one or aggregate in Prometheus.

Exposed at ``GET /api/metrics``. In production it is served only when METRICS_TOKEN is
set, and then only with ``Authorization: Bearer <token>``.
"""

import threading
from collections import defaultdict

Labels = tuple[tuple[str, str], ...]

_HELP: dict[str, tuple[str, str]] = {
    "http_requests_total": ("counter", "HTTP requests by route template, method and status."),
    "http_request_duration_seconds": ("summary", "HTTP request latency by route template."),
    "llm_requests_total": ("counter", "Requests admitted to LLM-backed endpoints."),
    "rate_limited_total": ("counter", "Requests refused by a rate limit, by bucket."),
    "auth_failures_total": ("counter", "Authentication failures, by reason."),
    "copilot_turns_total": ("counter", "Copilot turns by final status and mode."),
    "copilot_approvals_total": ("counter", "Copilot approval decisions."),
    "specialist_runs_total": ("counter", "Specialist agent runs by agent and status."),
    "model_errors_total": ("counter", "Model provider failures surfaced to users, by kind."),
    "parse_assist_total": ("counter", "LLM parse-fallback outcomes."),
}


class Registry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[Labels, float]] = defaultdict(lambda: defaultdict(float))
        self._sums: dict[str, dict[Labels, list[float]]] = defaultdict(dict)

    def inc(self, name: str, amount: float = 1.0, **labels: str) -> None:
        key = tuple(sorted(labels.items()))
        with self._lock:
            self._counters[name][key] += amount

    def observe(self, name: str, value: float, **labels: str) -> None:
        key = tuple(sorted(labels.items()))
        with self._lock:
            bucket = self._sums[name].setdefault(key, [0.0, 0.0])
            bucket[0] += value
            bucket[1] += 1

    def value(self, name: str, **labels: str) -> float:
        with self._lock:
            return self._counters[name].get(tuple(sorted(labels.items())), 0.0)

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._sums.clear()

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            names = sorted(set(self._counters) | set(self._sums))
            for name in names:
                kind, help_text = _HELP.get(name, ("counter", name))
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} {kind}")
                for labels, amount in sorted(self._counters.get(name, {}).items()):
                    lines.append(f"{name}{_fmt(labels)} {amount:g}")
                for labels, (total, count) in sorted(self._sums.get(name, {}).items()):
                    lines.append(f"{name}_sum{_fmt(labels)} {total:.6f}")
                    lines.append(f"{name}_count{_fmt(labels)} {count:g}")
        return "\n".join(lines) + "\n"


def _fmt(labels: Labels) -> str:
    if not labels:
        return ""
    escaped = (
        f'{key}="{value.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'
        for key, value in labels
    )
    return "{" + ",".join(escaped) + "}"


metrics = Registry()
