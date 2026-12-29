"""Shared FastAPI request dependencies and session-ownership lookup.

Centralises the session, object-storage, catalog-repository, and owned-analysis
dependencies that multiple routers need (`analyses`, `cards`, `consent`,
`economics`, `feedback`), eliminating router-to-router imports while letting
tests override any dependency once via ``app.dependency_overrides``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Final
from uuid import UUID

import structlog
from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from tcg_domain.repository import CardRepository
from tcg_shared.storage import ObjectStorage

from tcg_api.analysis.sessions import (
    AnalysisRecord,
    AnalysisStoreUnavailable,
    read_analysis,
    resolve_session,
)
from tcg_api.catalog.cards import PostgresCardRepository
from tcg_api.database import get_session_factory
from tcg_api.errors import ApiError, ErrorCode
from tcg_api.storage import get_object_storage

__all__ = [
    "SESSION_COOKIE",
    "analysis_session",
    "card_repository",
    "object_storage",
    "owned_analysis",
]

logger = structlog.get_logger(__name__)

#: The cookie the anonymous session token rides in. Named for what it is; it
#: carries no information beyond an opaque token.
SESSION_COOKIE: Final = "tcg_session"

_NOT_FOUND: Final = "No analysis is recorded under that identifier."
_UNREACHABLE: Final = "The analysis store could not be reached."
_CATALOG_UNREACHABLE: Final = "The card catalog could not be reached."
_IMAGES_UNREACHABLE: Final = "The image could not be stored."


def _unavailable(reason: str, message: str) -> ApiError:
    return ApiError(
        ErrorCode.PROVIDER_ERROR,
        message,
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        details={"reason": reason},
    )


async def analysis_session() -> AsyncIterator[AsyncSession]:
    """Yield a database session for one request. A dependency so tests can override it.

    Building the factory sits inside the guard because it reads
    ``TCG_API_DATABASE_URL``, and an unset or malformed value should be the same
    503 as an unreachable database rather than a 500.
    """
    try:
        factory = get_session_factory()
    except Exception as error:
        logger.warning("analysis.session_factory_unavailable", exc_info=True)
        raise _unavailable("analysis_store_unreachable", _UNREACHABLE) from error

    async with factory() as session:
        yield session


async def object_storage() -> ObjectStorage:
    """Yield the object store for one request. A dependency so tests can override it.

    Construction sits inside the guard because ``get_object_storage`` reads the
    ``TCG_API_STORAGE_*`` variables, and an unset bucket or key should be the
    same 503 as an unreachable store rather than a 500.
    """
    try:
        return get_object_storage()
    except Exception as error:
        logger.warning("analysis.object_storage_unavailable", exc_info=True)
        raise _unavailable("image_store_unreachable", _IMAGES_UNREACHABLE) from error


async def card_repository() -> AsyncIterator[CardRepository]:
    """Yield the card repository for one request. A dependency so tests can override it."""
    try:
        factory = get_session_factory()
    except Exception as error:
        logger.warning("catalog.session_factory_unavailable", exc_info=True)
        raise _unavailable("catalog_unreachable", _CATALOG_UNREACHABLE) from error

    async with factory() as session:
        yield PostgresCardRepository(session)


async def owned_analysis(db: AsyncSession, request: Request, analysis_id: UUID) -> AnalysisRecord:
    """Return the analysis if this session started it; uniform 404 on all four misses."""
    try:
        session_id = await resolve_session(db, request.cookies.get(SESSION_COOKIE))
        record = None if session_id is None else await read_analysis(db, analysis_id, session_id)
    except AnalysisStoreUnavailable as error:
        logger.warning("economics.analysis_could_not_be_read", exc_info=True)
        raise _unavailable("analysis_store_unreachable", _UNREACHABLE) from error

    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NOT_FOUND)
    return record
