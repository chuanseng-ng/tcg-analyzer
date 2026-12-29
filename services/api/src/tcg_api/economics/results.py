"""Results orchestration over stored predictions, snapshots, and economic configurations.

Extracted from ``routers/economics.py`` so both ``GET /analyses/{id}/results``
and ``POST /analyses/{id}/feedback-code`` call one service layer without
router-to-router imports.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final

import structlog
from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession
from tcg_domain.catalog import CardId
from tcg_domain.confidence import Confidence, InsufficientInformation
from tcg_domain.distribution import GradeDistribution
from tcg_domain.errors import CatalogUnavailable
from tcg_domain.grade import Grade
from tcg_economic_engine import (
    CompanyComparison,
    CompanyOutlook,
    GradedPrice,
    Recommendation,
    company_outlook,
    recommend,
    strategy_for,
)
from tcg_market_data import MarketSnapshot, PriceObservation, price_age, price_confidence

from tcg_api.analysis.images import ImageQuality, read_quality
from tcg_api.analysis.sessions import (
    AnalysisRecord,
    AnalysisStoreUnavailable,
    read_grade_predictions,
)
from tcg_api.catalog.cards import PostgresCardRepository
from tcg_api.config import Settings
from tcg_api.economics.store import (
    EconomicConfiguration,
    EconomicConfigurationUnavailable,
    read_configuration,
)
from tcg_api.errors import ApiError, ErrorCode
from tcg_api.market.snapshots import MarketSnapshotUnavailable, get_snapshot, resolve_prices

__all__ = [
    "ComputedResults",
    "PriceFreshness",
    "_freshness",
    "_graded_prices",
    "_image_quality",
    "_ladder",
    "_load_predictions",
    "_outlooks",
    "_with_refusals",
    "compute_results",
]

logger = structlog.get_logger(__name__)

_UNREACHABLE: Final = "The analysis store could not be reached."
_CONFIGURATION_UNREACHABLE: Final = "The economic configuration could not be stored."
_MARKET_UNREACHABLE: Final = "The market data store could not be reached."
_CATALOG_UNREACHABLE: Final = "The card catalog could not be reached."


def _unreachable(reason: str, message: str) -> ApiError:
    """503 `provider_error`, naming which store would not answer."""
    return ApiError(
        ErrorCode.PROVIDER_ERROR,
        message,
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        details={"reason": reason},
    )


def _ladder(
    observations: tuple[PriceObservation, ...], company: str
) -> tuple[tuple[PriceObservation, ...], PriceObservation | None]:
    """One company's graded observations and the card's raw one."""
    graded = tuple(
        observation
        for observation in observations
        if observation.grading_company == company and observation.grade is not None
    )
    raw = next(
        (observation for observation in observations if observation.grading_company is None),
        None,
    )
    return graded, raw


def _graded_prices(
    observations: tuple[PriceObservation, ...],
    company: str,
    *,
    at: datetime,
    stale_after: timedelta,
) -> tuple[dict[Grade, GradedPrice], GradedPrice | None]:
    """One company's ladder and the raw price, as the engine takes them."""

    def priced(observation: PriceObservation) -> GradedPrice:
        return GradedPrice(
            observation.price,
            price_confidence(observation, at=at, stale_after=stale_after),
        )

    graded, raw = _ladder(observations, company)
    return (
        {
            observation.grade: priced(observation)
            for observation in graded
            if observation.grade is not None
        },
        None if raw is None else priced(raw),
    )


@dataclass(frozen=True, slots=True)
class PriceFreshness:
    """Spec §38's `price_age` and `price_confidence` for one company's prices — #262."""

    raw_age: timedelta | None
    graded_age: timedelta | None
    confidence: Confidence | None


def _freshness(
    observations: tuple[PriceObservation, ...],
    company: str,
    *,
    at: datetime,
    stale_after: timedelta,
) -> PriceFreshness:
    """How old one company's prices are, and how far the weakest is trusted."""
    graded, raw = _ladder(observations, company)
    priced = (*graded, *(() if raw is None else (raw,)))
    return PriceFreshness(
        raw_age=None if raw is None else price_age(raw, at=at),
        graded_age=(
            None if not graded else max(price_age(observation, at=at) for observation in graded)
        ),
        confidence=(
            None
            if not priced
            else min(
                price_confidence(observation, at=at, stale_after=stale_after)
                for observation in priced
            )
        ),
    )


def _outlooks(
    document: Mapping[str, Any],
    configuration: EconomicConfiguration,
    observations: tuple[PriceObservation, ...],
    *,
    at: datetime,
    stale_after: timedelta,
) -> tuple[tuple[CompanyOutlook, ...], dict[str, InsufficientInformation]]:
    """#227's document, filtered to the configured companies on read."""
    predictions = document["predictions"]
    outlooks: list[CompanyOutlook] = []
    refusals: dict[str, InsufficientInformation] = {}
    for company in configuration.companies:
        entry = predictions[company]
        if "insufficient_information" in entry:
            refusals[company] = InsufficientInformation(entry["insufficient_information"])
            continue
        graded, raw = _graded_prices(observations, company, at=at, stale_after=stale_after)
        outlooks.append(
            company_outlook(
                company,
                GradeDistribution.from_mapping(entry["distribution"]),
                graded,
                raw,
                configuration.acquisition_cost,
                configuration.costs,
                distribution_confidence=Confidence(entry["model_confidence"]),
            )
        )
    return tuple(outlooks), refusals


def _image_quality(images: Iterable[ImageQuality]) -> Confidence | None:
    """The weakest photograph's verdict, or `None` when none was assessed."""
    scores = [image.quality_score for image in images if image.quality_score is not None]
    return None if not scores else Confidence(min(scores))


def _with_refusals(
    recommendation: Recommendation, refusals: Mapping[str, InsufficientInformation]
) -> Recommendation:
    """Put the companies whose model refused beside the engine's own unranked."""
    comparison = recommendation.comparison
    if not refusals or not isinstance(comparison, CompanyComparison):
        return recommendation
    return replace(
        recommendation,
        comparison=replace(comparison, unranked={**comparison.unranked, **refusals}),
    )


async def _load_predictions(
    db: AsyncSession,
    record: AnalysisRecord,
    configuration: EconomicConfiguration,
    snapshot: MarketSnapshot | None,
    *,
    at: datetime,
    stale_after: timedelta,
) -> (
    tuple[tuple[CompanyOutlook, ...], dict[str, InsufficientInformation], dict[str, PriceFreshness]]
    | None
):
    """Every configured company's figures and price ages, or `None` if the step never ran."""
    try:
        document = await read_grade_predictions(db, record.id)
    except AnalysisStoreUnavailable as error:
        logger.warning("economics.predictions_could_not_be_read", exc_info=True)
        raise _unreachable("analysis_store_unreachable", _UNREACHABLE) from error
    if document is None:
        return None

    observations: tuple[PriceObservation, ...] = ()
    if snapshot is not None and record.card_id is not None:
        try:
            card = await PostgresCardRepository(db).get(CardId(record.card_id))
        except CatalogUnavailable as error:
            logger.warning("economics.card_could_not_be_read", exc_info=True)
            raise _unreachable("catalog_unreachable", _CATALOG_UNREACHABLE) from error
        try:
            observations = () if card is None else await resolve_prices(db, snapshot, card)
        except MarketSnapshotUnavailable as error:
            logger.warning("economics.prices_could_not_be_read", exc_info=True)
            raise _unreachable("market_store_unreachable", _MARKET_UNREACHABLE) from error

    outlooks, refusals = _outlooks(
        document, configuration, observations, at=at, stale_after=stale_after
    )
    freshness = {
        outlook.company: _freshness(observations, outlook.company, at=at, stale_after=stale_after)
        for outlook in outlooks
    }
    return outlooks, refusals, freshness


@dataclass(frozen=True, slots=True)
class ComputedResults:
    """What one analysis has arrived at, from the record it stored."""

    configuration: EconomicConfiguration | None
    snapshot: MarketSnapshot | None
    stale_after: timedelta
    outlooks: tuple[CompanyOutlook, ...]
    refusals: dict[str, InsufficientInformation]
    freshness: dict[str, PriceFreshness]
    recommendation: Recommendation | None
    predicted: bool


async def compute_results(
    db: AsyncSession,
    record: AnalysisRecord,
    settings: Settings,
    *,
    at: datetime,
) -> ComputedResults:
    """Every figure `GET /analyses/{id}/results` reports, and §44's verdict."""
    try:
        configuration = (
            None
            if record.economic_configuration_id is None
            else await read_configuration(db, record.economic_configuration_id)
        )
    except EconomicConfigurationUnavailable as error:
        logger.warning("economics.configuration_could_not_be_read", exc_info=True)
        raise _unreachable(
            "economic_configuration_store_unreachable", _CONFIGURATION_UNREACHABLE
        ) from error

    try:
        snapshot = (
            None
            if record.market_snapshot_id is None
            else await get_snapshot(db, record.market_snapshot_id)
        )
    except MarketSnapshotUnavailable as error:
        logger.warning("economics.snapshot_could_not_be_read", exc_info=True)
        raise _unreachable("market_store_unreachable", _MARKET_UNREACHABLE) from error

    stale_after = timedelta(days=settings.market_stale_after_days)
    predicted = (
        None
        if configuration is None
        else await _load_predictions(
            db, record, configuration, snapshot, at=at, stale_after=stale_after
        )
    )

    outlooks: tuple[CompanyOutlook, ...] = ()
    refusals: dict[str, InsufficientInformation] = {}
    freshness: dict[str, PriceFreshness] = {}
    recommendation: Recommendation | None = None
    if configuration is not None and predicted is not None:
        outlooks, refusals, freshness = predicted
        try:
            quality = _image_quality(await read_quality(db, record.id))
        except AnalysisStoreUnavailable as error:
            logger.warning("economics.image_quality_could_not_be_read", exc_info=True)
            raise _unreachable("analysis_store_unreachable", _UNREACHABLE) from error
        if quality is not None:
            recommendation = _with_refusals(
                recommend(
                    outlooks,
                    strategy_for(configuration.optimization_mode),
                    image_quality=quality,
                    thresholds=configuration.thresholds,
                ),
                refusals,
            )

    return ComputedResults(
        configuration=configuration,
        snapshot=snapshot,
        stale_after=stale_after,
        outlooks=outlooks,
        refusals=refusals,
        freshness=freshness,
        recommendation=recommendation,
        predicted=predicted is not None,
    )
