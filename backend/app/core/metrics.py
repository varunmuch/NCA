"""
A tiny in-process metrics registry that renders Prometheus text.

Why not prometheus_client: one process, three metric kinds, and no new
dependency to pin. Labels are route templates and fixed words only, never
anything a student typed.
"""

from __future__ import annotations

import threading
from collections import defaultdict

BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 30, 60, 120)

_lock = threading.Lock()
_counters: dict[tuple[str, tuple], float] = defaultdict(float)
_histograms: dict[tuple[str, tuple], dict] = {}
_help: dict[str, str] = {}


def _key(name: str, labels: dict[str, str]) -> tuple[str, tuple]:
    return name, tuple(sorted(labels.items()))


def describe(name: str, text: str) -> None:
    _help[name] = text


def inc(name: str, amount: float = 1, **labels: str) -> None:
    with _lock:
        _counters[_key(name, labels)] += amount


def observe(name: str, value: float, **labels: str) -> None:
    key = _key(name, labels)

    with _lock:
        hist = _histograms.setdefault(key, {"buckets": [0] * len(BUCKETS), "sum": 0.0, "count": 0})
        hist["sum"] += value
        hist["count"] += 1

        for index, bound in enumerate(BUCKETS):
            if value <= bound:
                hist["buckets"][index] += 1


def reset() -> None:
    """For tests."""

    with _lock:
        _counters.clear()
        _histograms.clear()


def counter_value(name: str, **labels: str) -> float:
    return _counters.get(_key(name, labels), 0.0)


def _labels(pairs: tuple, extra: dict | None = None) -> str:
    items = list(pairs) + list((extra or {}).items())

    if not items:
        return ""

    inner = ",".join('%s="%s"' % (k, str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")) for k, v in items)
    return "{" + inner + "}"


def render(gauges: dict[str, float] | None = None) -> str:
    """Prometheus text format (version 0.0.4)."""

    lines: list[str] = []
    seen: set[str] = set()

    def header(name: str, kind: str) -> None:
        if name not in seen:
            seen.add(name)

            if name in _help:
                lines.append(f"# HELP {name} {_help[name]}")

            lines.append(f"# TYPE {name} {kind}")

    with _lock:
        for (name, pairs), value in sorted(_counters.items()):
            header(name, "counter")
            lines.append(f"{name}{_labels(pairs)} {value:g}")

        for (name, pairs), hist in sorted(_histograms.items()):
            header(name, "histogram")

            for bound, count in zip(BUCKETS, hist["buckets"], strict=True):
                lines.append(f"{name}_bucket{_labels(pairs, {'le': f'{bound:g}'})} {count}")

            lines.append(f"{name}_bucket{_labels(pairs, {'le': '+Inf'})} {hist['count']}")
            lines.append(f"{name}_sum{_labels(pairs)} {hist['sum']:.6f}")
            lines.append(f"{name}_count{_labels(pairs)} {hist['count']}")

    for name, value in sorted((gauges or {}).items()):
        header(name, "gauge")
        lines.append(f"{name} {value:g}")

    return "\n".join(lines) + "\n"


describe("cie_http_requests_total", "HTTP requests by method, route template and status")
describe("cie_http_request_seconds", "HTTP request latency by route template")
describe("cie_model_calls_total", "Model calls that got a slot, by priority")
describe("cie_model_call_seconds", "Time a model slot was held")
describe("cie_model_busy_rejections_total", "Model calls turned away because the model was busy")
describe("cie_jobs_queued", "Jobs waiting in the queue")
