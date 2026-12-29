"""Lightweight, zero-dependency Prometheus text-format HTTP metrics registry.

Records request counts and latency histograms keyed by ``(method, route, status)``
where ``route`` is always the FastAPI route template (or ``"unmatched"`` for
404s) — never a raw request path, keeping analysis IDs and bearer codes out of
metrics cardinality and logs (spec §54).
"""

from __future__ import annotations

import math
from collections import defaultdict
from threading import Lock
from typing import Final

__all__ = ["DURATION_BUCKETS", "MetricsRegistry", "get_metrics_registry"]

#: Latency histogram upper bounds in seconds, including 0.25 s (the p95 budget
#: documented in `docs/observability.md`).
DURATION_BUCKETS: Final[tuple[float, ...]] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    math.inf,
)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class MetricsRegistry:
    """Thread-safe in-process registry for HTTP counter and latency histograms."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self._duration_buckets: dict[tuple[str, str, float], int] = defaultdict(int)
        self._duration_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._duration_count: dict[tuple[str, str], int] = defaultdict(int)

    def observe_http_request(
        self,
        *,
        method: str,
        route: str | None,
        status: int | None,
        duration_seconds: float,
    ) -> None:
        route_label = route if route is not None else "unmatched"
        status_label = str(status) if status is not None else "unknown"
        with self._lock:
            self._requests[(method, route_label, status_label)] += 1
            self._duration_sum[(method, route_label)] += duration_seconds
            self._duration_count[(method, route_label)] += 1
            for bound in DURATION_BUCKETS:
                if duration_seconds <= bound:
                    self._duration_buckets[(method, route_label, bound)] += 1

    def render_prometheus(self) -> str:
        """Render all recorded metrics in Prometheus 0.0.4 text exposition format."""
        lines: list[str] = [
            "# HELP tcg_api_http_requests_total Total HTTP requests handled by route template.",
            "# TYPE tcg_api_http_requests_total counter",
        ]
        with self._lock:
            for (method, route, status), count in sorted(self._requests.items()):
                lines.append(
                    f'tcg_api_http_requests_total{{method="{_escape(method)}",'
                    f'route="{_escape(route)}",status="{_escape(status)}"}} {count}'
                )

            lines.append(
                "# HELP tcg_api_http_request_duration_seconds "
                "HTTP request duration histogram in seconds."
            )
            lines.append("# TYPE tcg_api_http_request_duration_seconds histogram")
            for method, route in sorted(self._duration_count):
                escaped_method = _escape(method)
                escaped_route = _escape(route)
                for bound in DURATION_BUCKETS:
                    le = "+Inf" if math.isinf(bound) else f"{bound:g}"
                    bucket_count = self._duration_buckets.get((method, route, bound), 0)
                    lines.append(
                        f'tcg_api_http_request_duration_seconds_bucket{{method="{escaped_method}",'
                        f'route="{escaped_route}",le="{le}"}} {bucket_count}'
                    )
                lines.append(
                    f'tcg_api_http_request_duration_seconds_sum{{method="{escaped_method}",'
                    f'route="{escaped_route}"}} {self._duration_sum[(method, route)]:.6f}'
                )
                lines.append(
                    f'tcg_api_http_request_duration_seconds_count{{method="{escaped_method}",'
                    f'route="{escaped_route}"}} {self._duration_count[(method, route)]}'
                )
        return "\n".join(lines) + "\n"


_REGISTRY = MetricsRegistry()


def get_metrics_registry() -> MetricsRegistry:
    """Return the process-wide HTTP metrics registry."""
    return _REGISTRY
