# `services/api`

The FastAPI HTTP surface, Celery background worker entrypoint, database schema
domains, and operator CLI scripts.

V1 deploys one API container (`api.Dockerfile`, without OpenCV or ML packages)
and one isolated worker container (`worker.Dockerfile`, adding the `worker` `uv`
extra with all 12 active `tcg-ml-*` packages and `pillow-heif`) from this same
package so enqueued jobs and workers cannot drift.

## Package layout

| Path | Responsibility |
| --- | --- |
| `src/tcg_api/app.py`, `main.py` | `create_app()` ASGI factory, middleware ordering (`RequestLogMiddleware`, `CORSMiddleware`, `_UnexpectedErrorMiddleware`) |
| `src/tcg_api/config.py`, `logging.py`, `version.py` | `Settings` (`TCG_API_*`), structlog JSON/console logging, distribution version |
| `src/tcg_api/database.py`, `tables.py`, `table_registry.py` | Async SQLAlchemy Core engine and complete `MetaData` registry read by Alembic |
| `src/tcg_api/errors.py`, `rate_limit.py`, `codes.py` | Spec §66 8-code error envelope, Redis fixed-window limiter, one-time Crockford base32 bearer codes |
| `src/tcg_api/routers/` | 11 FastAPI routers (`health`, `readiness`, `catalog`, `cards`, `grading`, `market`, `analyses`, `economics`, `feedback`, `consent`, `annotation`) |
| `src/tcg_api/analysis/` | Session cookies, upload validation & lossless EXIF strip, Celery jobs/worker/beat, quality/condition/grading wiring, retention/stall/orphan sweeps |
| `src/tcg_api/catalog/` | Card catalog SQL adapter, fixtures seed (`tcg-seed-catalog`), TCGdex importer (`tcg-import-catalog`), immutable `card_database_versions` |
| `src/tcg_api/grading/` | Published grading standards tables & seed (`tcg-seed-grading-rules`) |
| `src/tcg_api/market/` | Append-only `market_observations`, temporal `market_snapshots`, FX rates, quarantine, daily `tcg_api.market.ingest` task |
| `src/tcg_api/economics/` | Immutable `economic_configurations` store & results composition |
| `src/tcg_api/datasets/` | Provenance-gated corpus tables, single/batch ingestion, normalization, dHash dedupe, versioning/restore, evaluation CLIs |
| `src/tcg_api/models/` | Immutable `model_bundles` registry & CLI (`tcg-register-model-bundle`) |
| `src/tcg_api/feedback/` | 180-day `grade_feedback` tables, expiry sweep, and manual review CLI (`tcg-review-grade-feedback`) |

## Key contracts

- **HTTP endpoints, refusals, caching, and rate limits:** see [`docs/api.md`](../../docs/api.md) and live OpenAPI docs at `/docs`.
- **Database schema, migrations, and all 16 operator CLIs:** see [`docs/database.md`](../../docs/database.md).
- **Worker pipeline, container split, and sweeps:** see [`docs/analysis-pipeline.md`](../../docs/analysis-pipeline.md) and [`docs/development.md`](../../docs/development.md#background-jobs).
- **Environment variables:** see [`.env.example`](../../.env.example) and [`README.md#configuration`](../../README.md#configuration).

## Running locally

```bash
uv run uvicorn tcg_api.main:app --reload   # http://localhost:8000
uv run pytest services/api                 # API unit & purity tests
uv run tcg-seed-catalog                    # load hand-authored catalog fixtures
```
