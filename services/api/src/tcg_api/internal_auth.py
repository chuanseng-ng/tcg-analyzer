"""Defense-in-depth token gate for ``/internal/*`` endpoints.

ADR 0009 isolates internal routes by deployment ingress topology (the reverse
proxy never routes ``/internal/*``). When ``TCG_API_INTERNAL_TOKEN`` is set,
this dependency adds a second, application-level gate: requests without a
matching ``X-Internal-Token`` header receive a bare 404, identical to an
unrouted path, so an exposed port or misconfigured proxy cannot silently open
internal tooling.
"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Header, HTTPException, status

from tcg_api.config import get_settings

__all__ = ["INTERNAL_TOKEN_HEADER", "require_internal_token"]

INTERNAL_TOKEN_HEADER = "X-Internal-Token"  # noqa: S105


def require_internal_token(
    x_internal_token: Annotated[
        str | None,
        Header(alias=INTERNAL_TOKEN_HEADER, include_in_schema=False),
    ] = None,
) -> None:
    """Require ``X-Internal-Token`` to match ``TCG_API_INTERNAL_TOKEN`` when configured.

    When ``TCG_API_INTERNAL_TOKEN`` is unset (local development), requests pass
    through unchanged. Uses constant-time comparison and returns a bare 404 on
    mismatch to avoid advertising internal surfaces.
    """
    configured = get_settings().internal_token
    if configured is None:
        return
    expected = configured.get_secret_value()
    if x_internal_token is None or not hmac.compare_digest(x_internal_token, expected):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
