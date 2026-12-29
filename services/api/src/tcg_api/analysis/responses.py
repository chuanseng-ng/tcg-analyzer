"""Shared analysis response DTOs reused across routers without router-to-router imports."""

from __future__ import annotations

from pydantic import BaseModel, Field

from tcg_api.analysis.failures import FailureReason
from tcg_api.analysis.sessions import AnalysisRecord
from tcg_api.errors import ErrorCode

__all__ = ["FailureResponse", "failure_of"]


class FailureResponse(BaseModel):
    """Why a `failed` analysis failed — #265, spec §66, §54.

    A stored fact, never a guess: written by the worker in the same statement
    as the move to `failed`, and never re-derived from the photographs by any
    consumer. No message and no exception text travel with it.
    """

    code: ErrorCode = Field(
        description=(
            "Spec §66's code — only ever `image_quality_failure`, when the §19 "
            "gate refused a photograph (the one failure the user can fix), or "
            "`analysis_failed`, for everything else. The taxonomy stays closed "
            "at eight (ADR 0005); the reason is the second field, not a code."
        ),
        examples=["image_quality_failure"],
    )
    reason: FailureReason = Field(
        description=(
            "The closed vocabulary of why: `unusable_photograph`, "
            "`catalog_unavailable`, `grading_rules_unavailable`, "
            "`image_store_unavailable`, `model_failed` (a grading model *raised*, "
            "or the stored condition assessment was one the domain refused — a "
            "model that declined is a stored refusal, not a failure), "
            "`job_dead_lettered` (the runner gave up on something with no name "
            "here), and `timed_out` / `stalled`, reserved for the bounding "
            "issue and written by nobody yet."
        ),
        examples=["unusable_photograph"],
    )


def failure_of(record: AnalysisRecord) -> FailureResponse | None:
    """The stored failure, or `None` on a row that has not failed.

    The two columns are `NULL` together or set together — the table's CHECK —
    so one test on either is the whole question. Shared between the analysis
    and results routes without coupling the two routers.
    """
    if record.failure_code is None or record.failure_reason is None:
        return None
    return FailureResponse(
        code=ErrorCode(record.failure_code), reason=FailureReason(record.failure_reason)
    )
