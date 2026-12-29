"""add composite indexes for market snapshots, ingestion runs, and training images

Adds the four deferred query-scalability indexes before live daily market
ingestion scales up:

- `ix_market_observations_provider_card_created_at` for temporal snapshot reads
- `ix_market_snapshots_provider_generated_at` for current-snapshot lookups
- `ix_market_ingestion_runs_started_at` for ingestion run monitoring
- `ix_training_images_acquired_at` for provenance chronological audits

Revision ID: c4d8e1f2a709
Revises: 9b3f6d2e8a41
Create Date: 2026-12-29 00:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "c4d8e1f2a709"
down_revision: str | None = "9b3f6d2e8a41"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_market_observations_provider_card_created_at",
        "market_observations",
        ["provider_id", "card_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_market_snapshots_provider_generated_at",
        "market_snapshots",
        ["provider_id", "generated_at"],
        unique=False,
    )
    op.create_index(
        "ix_market_ingestion_runs_started_at",
        "market_ingestion_runs",
        ["started_at"],
        unique=False,
    )
    op.create_index(
        "ix_training_images_acquired_at",
        "training_images",
        ["acquired_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_training_images_acquired_at", table_name="training_images")
    op.drop_index("ix_market_ingestion_runs_started_at", table_name="market_ingestion_runs")
    op.drop_index("ix_market_snapshots_provider_generated_at", table_name="market_snapshots")
    op.drop_index(
        "ix_market_observations_provider_card_created_at",
        table_name="market_observations",
    )
