"""Internal Prometheus scrape endpoint (`/internal/metrics`).

Omitted from the public OpenAPI schema (not a frontend JSON contract), blocked
from the public origin by Caddy's `@public` allow-list, and guarded by
``require_internal_token`` when ``TCG_API_INTERNAL_TOKEN`` is configured.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from tcg_api.internal_auth import require_internal_token
from tcg_api.metrics import get_metrics_registry

__all__ = ["router"]

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

router = APIRouter(
    prefix="/internal",
    tags=["internal: observability"],
    dependencies=[Depends(require_internal_token)],
)


@router.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    """Return in-process HTTP counters and latency histograms in Prometheus text format."""
    return Response(
        content=get_metrics_registry().render_prometheus(),
        media_type=PROMETHEUS_CONTENT_TYPE,
        headers={"Cache-Control": "no-store"},
    )
