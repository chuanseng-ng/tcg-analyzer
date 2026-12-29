<div align="center">

<img src="docs/assets/icon.svg" alt="TCG Grading Advisor icon" width="112" height="112" />

# TCG Grading Advisor (`tcg-analyzer`)

**Photograph an ungraded Pokémon card, front and back — get its identity, physical condition, per-company grade probability distributions, market values, grading economics, and a clear recommendation on whether grading is worth the cost.**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![TypeScript / Next.js 15](https://img.shields.io/badge/Next.js-15%20%2F%20React%2019-000000?style=flat-square&logo=nextdotjs&logoColor=white)](apps/web/package.json)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async%20API-009688?style=flat-square&logo=fastapi&logoColor=white)](services/api/pyproject.toml)
[![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17-4169E1?style=flat-square&logo=postgresql&logoColor=white)](docs/database.md)
[![RustFS S3](https://img.shields.io/badge/Storage-RustFS%20S3-F97316?style=flat-square)](docs/adr/0013-the-object-store-is-rustfs.md)
[![Redis + Celery](https://img.shields.io/badge/Queue-Redis%20%2B%20Celery-DC382D?style=flat-square&logo=redis&logoColor=white)](docs/development.md#background-jobs)

[Quick Start](#run-the-whole-thing) · [Architecture](#architecture) · [V1 Scope](#v1-scope) · [Repository Layout](#repository-layout) · [Checks](#checks) · [Documentation](#documentation)

</div>

---

> [!IMPORTANT]
> **This is not an official grading service.** It does not authenticate cards or detect counterfeits. Every grade prediction is a **probability distribution** (`Σ P(g) = 1`), never a guaranteed grade or promise of what PSA, TAG, or BGS will issue.

What it answers is the question grading companies do not: ***given this card, in this condition, at today's prices, is paying to grade it worth it?***

Two strictly decoupled halves produce that answer — **the ML pipeline predicts the physical/graded outcome, and the economic engine decides whether that outcome is worth pursuing.** Neither imports or depends on the other's internals; that boundary is enforced in code and tests.

<p align="center">
  <img src="docs/assets/pipeline-infographic.svg" alt="TCG Grading Advisor two-half architecture and end-to-end analysis pipeline" width="100%" />
</p>

---

## Quick Start

### Prerequisites

- **Node 20+** with `pnpm` — pinned via `packageManager` and provisioned by Corepack (`npm install --global corepack && corepack enable pnpm`, or prefix with `corepack pnpm ...`).
- **[uv](https://docs.astral.sh/uv/)** — Python version is pinned in `.python-version` and managed automatically by `uv`.
- **Docker** with Compose **v2.22+** — only required to run the full stack, not for unit tests (`docker compose version`).

### Run the whole thing

```bash
docker compose -f infrastructure/local/docker-compose.yml up -d --wait
```

That single command brings up the entire stack from a fresh clone: PostgreSQL, RustFS, Redis, database migrations, bucket initialization, FastAPI, Celery worker (with beat sweeps), the consumer web app, and the internal annotation tool.

| Surface | Local URL | Purpose |
| --- | --- | --- |
| **Web application** | <http://localhost:3000> | Consumer mobile-first grading advisor (`@tcg/web`) |
| **Annotation tool** | <http://localhost:3001> | Internal dataset annotator (`@tcg/annotation`) — **never public** |
| **FastAPI backend** | <http://localhost:8000> | REST API — `/health`, `/readiness`, `/docs` (OpenAPI) |
| **Object-store console** | <http://localhost:9001> | RustFS S3-compatible bucket inspector |

When <http://localhost:3000> shows **"Analysis API reachable"**, every layer of the stack is wired and talking.

- Swap `up` for `watch` for live hot reload (files sync into containers rather than bind-mounting).
- Stop with `down`, or `down -v` to wipe the local database and object-store volumes.
- For fast host-based development loops (what CI runs), see [`docs/development.md`](docs/development.md) and [`infrastructure/local/README.md`](infrastructure/local/README.md).

### Local Workspace Setup

```bash
cp .env.example .env    # local configuration; `.env` is never committed
pnpm install            # resolve the TypeScript workspace
uv sync --all-packages  # resolve all Python workspace members
uv run pytest           # repository-level and per-package tests
```

---

## Architecture

Photographs are sanitized, checked by an 11-condition quality gate, normalized into a raw 804×1104 artifact, distilled into a company-neutral condition representation, and scored independently by separate PSA, TAG, and BGS predictors. Those grade probability distributions then cross a pure domain boundary to meet a pre-ingested market snapshot and the user's SGD cost configuration inside the economic engine.

<p align="center">
  <img src="docs/assets/invariants-infographic.svg" alt="Six non-negotiable architectural invariants" width="100%" />
</p>

### Runtime & Deployment Topology

Logical boundaries are kept clean in the monorepo without premature microservices: V1 deploys as **one API**, **one isolated CV/ML worker**, and **two Next.js frontends** backed by PostgreSQL, RustFS, and Redis.

```mermaid
flowchart LR
    subgraph Clients["Frontends (Next.js 15 / React 19)"]
        Web["apps/web<br/>Consumer UI (:3000)"]
        Ann["apps/annotation<br/>Internal Annotator (:3001)<br/><i>internal ingress only</i>"]
    end

    subgraph Backend["Python Runtime (services/api)"]
        API["FastAPI API (:8000)<br/>No OpenCV / No ML extras"]
        Worker["Celery Worker + Beat<br/>Isolated zero-egress container<br/><i>worker uv extra (13 ML/CV pkgs)</i>"]
    end

    subgraph Data["Backing Stores"]
        PG[("PostgreSQL 17<br/>25 tables · 16 triggers")]
        S3[("RustFS (S3 API)<br/>Originals & 804×1104 PNGs")]
        Redis[("Redis 8<br/>Celery broker & rate limits")]
    end

    Web -->|"/analyses, /cards, /grading-companies"| API
    Ann -->|"/internal/annotation/*"| API
    API -->|Enqueue jobs & rate limit| Redis
    API -->|SQLAlchemy Core async| PG
    API -->|ObjectStorage port| S3
    Redis -->|Deliver analysis & sweeps| Worker
    Worker -->|Read/write artifacts| S3
    Worker -->|Atomic claim & commit| PG
```

### V1 Analysis Lifecycle

Worker runs are idempotent and transactional: condition assessment and per-company grade prediction execute as soon as photographs pass the quality gate, while economics wait until the user confirms the card from the catalog and supplies their grading costs.

```mermaid
stateDiagram-v2
    [*] --> created : POST /analyses
    created --> uploaded : POST /analyses/{id}/images (front + back)
    uploaded --> identifying : POST /analyses/{id}/run (worker claims row)

    identifying --> awaiting_confirmation : Gate passes → Condition + PSA/TAG/BGS distributions committed
    identifying --> failed : Unusable photo / timeout (60s soft) / stalled (15m sweep)

    awaiting_confirmation --> analyzing : POST /analyses/{id}/confirm-card
    analyzing --> calculating : POST /analyses/{id}/economic-configuration
    calculating --> completed : Economic engine evaluates snapshot + costs

    completed --> [*] : Expires after 7 days (objects-before-rows sweep)
    failed --> [*]
```

### The Reproducibility Record

Every analysis records the exact artifacts and versions it was computed against so historical answers can be re-derived rather than re-guessed. `GET /analyses/{id}` returns all eight fields under `reproducibility`, enforced write-once by a PostgreSQL `BEFORE UPDATE` trigger:

| Field | Captured When | Value in V1 |
| --- | --- | --- |
| `analysis_id` | Creation | The analysis's own UUID |
| `application_version` | Worker claim | Installed `tcg-api` distribution version that ran the job |
| `card_database_version` | Worker claim | Current published catalog version identifier |
| `image_sha256` | Upload | Per-side SHA-256 digest of the **stored** (metadata-stripped) bytes |
| `model_bundle_version` | Worker claim | Composed condition version joined with the PSA, TAG, and BGS predictor versions |
| `grading_rules_version` | Worker claim | All three published company standards in force at claim time, in slug order |
| `market_snapshot_id` | Worker claim | Latest pre-ingested snapshot ID (`null` until a live `QuoteSource` ingests prices) |
| `economic_configuration_id` | Cost submission | Immutable ID recorded when the user posts `POST /analyses/{id}/economic-configuration` (`null` until configured) |

Read **[`docs/architecture.md`](docs/architecture.md)** before making structural changes, [`docs/analysis-pipeline.md`](docs/analysis-pipeline.md) for stage-by-stage CV/ML behavior, and [`docs/adr/`](docs/adr) for the 13 accepted Architecture Decision Records.

---

## V1 Scope

| Dimension | Included in V1 | Deliberately Excluded (Designed for Later) |
| --- | --- | --- |
| **Cards** | Pokémon (English & Japanese) | Other TCGs (domain is already TCG-agnostic) |
| **Grading Companies** | PSA (18 grades), TAG (18 grades), BGS (19 grades incl. `9.5`) | CGC, ARS (plug in via `GradingCompanyAdapter`) |
| **Input & Analysis** | Front & back mobile/desktop photos; identification confirmation, centering, corners, edges, surface, confidence | Guided photography, slab analysis, crack-and-resubmit, counterfeit detection, defect overlays in consumer UI |
| **Economics & Output** | Per-company grade distributions, market values, SGD grading/shipping/insurance/misc/selling costs, dual-basis ROI & recommendation | Global currencies, regional presets, direct grading submission, direct card selling, monetization |
| **Sessions** | Anonymous 7-day expiring sessions, mobile-first & desktop-compatible | User accounts, authentication, collections, portfolio tracking, social features |

---

## Repository Layout

| Path | Language / Role | Contents |
| --- | --- | --- |
| [`apps/`](apps/README.md) | TypeScript (`pnpm`) | `web` (Next.js consumer app) and `annotation` (internal dataset annotator) |
| [`services/`](services/README.md) | Python (`uv`) | `api` (FastAPI + Celery worker + CLIs), plus logical placeholders `analysis`, `market-data`, `ingestion` |
| [`ml/`](ml/README.md) | Python (`uv`) | `image-quality`, `card-detection`, `normalization`, `card-identification`, `centering`, `corners`, `edges`, `surface`, `condition`, `grading/{psa,tag,bgs}`, `evaluation` |
| [`packages/`](packages/README.md) | Python (`uv`) | Shared pure libraries: `domain`, `grading-companies`, `market-data`, `economic-engine`, `shared` |
| [`database/`](database/README.md) | SQL / Alembic | 26 linear migrations, catalog & grading-rule seeds, fixtures |
| [`datasets/`](datasets/README.md) | Docs & Manifests | Provenance schemas, contributor grant, published JSON manifests — **never images** |
| [`infrastructure/`](infrastructure/README.md) | Docker / Caddy | Local Compose stack, production overlay, multi-stage Dockerfiles |
| [`docs/`](docs/README.md) | Markdown & SVGs | Architecture, API contract, runbooks, research audits, ADRs, and visual assets |
| [`tests/`](tests/README.md) | Python (`pytest`) | Repo-wide architectural fitness functions (structure, docs, compose, predictor divergence, feedback wall) |

Every directory carries its own `README.md` describing its boundary and responsibility.

---

## Toolchain & Configuration

Two workspaces split strictly by language — see [ADR 0001](docs/adr/0001-language-boundaries-in-the-monorepo.md). Frontend API types are generated directly from FastAPI's OpenAPI schema rather than shared across languages.

| Workspace | Package Manager | Members |
| --- | --- | --- |
| **TypeScript** | `pnpm` (`pnpm-workspace.yaml`) | `apps/*` |
| **Python** | `uv` (`pyproject.toml`) | `packages/*`, `services/*`, `ml/*` |

### Configuration

Every environment variable the stack reads is documented with safe local placeholders in [`.env.example`](.env.example). Copy it to `.env` (gitignored — never commit real credentials). `tests/test_environment_example.py` asserts exact bidirectional parity between code settings and `.env.example`.

- **Fail-fast on invalid values, tolerant on absence:** a malformed `TCG_API_DATABASE_URL` stops startup immediately with a clear error; an *unset* URL lets the API start so `/health` responds while `/readiness` reports `database: unavailable`.
- **Single source of env reads:** backend settings live exclusively in [`services/api/src/tcg_api/config.py`](services/api/src/tcg_api/config.py), and frontend settings in [`apps/web/lib/env.ts`](apps/web/lib/env.ts) and [`apps/annotation/lib/env.ts`](apps/annotation/lib/env.ts).

### Checks

CI runs these exact checks — a green local run matches CI:

```bash
# Python lint, format, strict typecheck, and unit/architecture tests
uv run ruff check .
uv run ruff format --check .
uv run mypy packages/domain/src packages/shared/src packages/grading-companies/src packages/market-data/src packages/economic-engine/src services/api/src ml/image-quality/src ml/card-detection/src ml/normalization/src ml/centering/src ml/corners/src ml/edges/src ml/surface/src ml/condition/src ml/evaluation/src ml/grading/psa/src ml/grading/tag/src ml/grading/bgs/src
uv run pytest -m "not integration and not object_storage and not network"

# Consumer web app (@tcg/web)
pnpm --filter @tcg/web lint
pnpm --filter @tcg/web format:check
pnpm --filter @tcg/web gen:api-types:check
pnpm --filter @tcg/web typecheck
pnpm --filter @tcg/web test
pnpm --filter @tcg/web build

# Internal annotation tool (@tcg/annotation)
pnpm --filter @tcg/annotation lint
pnpm --filter @tcg/annotation format:check
pnpm --filter @tcg/annotation gen:api-types:check
pnpm --filter @tcg/annotation typecheck
pnpm --filter @tcg/annotation test
pnpm --filter @tcg/annotation build

# Browser end-to-end journey (requires seeded Compose stack)
pnpm --filter @tcg/web e2e
```

If `gen:api-types:check` fails, the FastAPI OpenAPI schema and committed TypeScript types have diverged. Regenerate and commit:

```bash
pnpm --filter @tcg/web gen:api-types
pnpm --filter @tcg/annotation gen:api-types
```

---

## Contributing

Read [`CONTRIBUTING.md`](CONTRIBUTING.md) for working conventions: one primary capability per PR, Conventional Commits, PR description headings, and the Definition of Done.

> [!CAUTION]
> **Never commit model weights, card/training photographs, API keys, or provider credentials**, and **never skip Git hooks**. Because this repository may be open-sourced, proprietary assets must never enter Git history.

---

## Documentation

Browse the full organized index in [`docs/README.md`](docs/README.md) or jump straight to a guide:

### Architecture & Contracts
| Document | What You'll Find |
| --- | --- |
| [`docs/architecture.md`](docs/architecture.md) | Master rule, domain & pipeline diagrams, invariants, immutability, V1 boundary |
| [`docs/analysis-pipeline.md`](docs/analysis-pipeline.md) | Stage-by-stage CV/ML pipeline (detection, quality gate, normalization, condition, grading) & worker bounds |
| [`docs/api.md`](docs/api.md) | All 24 HTTP routes, refusal semantics, error codes, caching, rate limits, `/internal/annotation` |
| [`docs/adr/`](docs/adr) | 13 accepted Architecture Decision Records (language split, storage port, ROI basis, provenance, RustFS) |

### Development, Database & Operations
| Document | What You'll Find |
| --- | --- |
| [`docs/development.md`](docs/development.md) | Host-based workflows, Docker build targets, Celery worker & beat sweeps, structured logging |
| [`docs/database.md`](docs/database.md) | Alembic migrations, 14 operator CLIs, catalog import, dataset/market/model tables, pytest markers |
| [`docs/retention.md`](docs/retention.md) | 7-day expiry policy, exemptions (`grade_feedback`, consented copies), and objects-before-rows sweeps |
| [`docs/v1-trial-setup.md`](docs/v1-trial-setup.md) | Running a V1 beta trial locally or on the hosted production overlay |
| [`infrastructure/deployment/README.md`](infrastructure/deployment/README.md) | Production Compose overlay, Caddy ingress allow-list, TLS Redis, IAM-scoped RustFS |

### ML Corpus, Governance & Audits
| Document | What You'll Find |
| --- | --- |
| [`docs/model-training-and-testing.md`](docs/model-training-and-testing.md) | Corpus-to-serving loop, Wilson sample-size math, evaluation harnesses, submission batches |
| [`docs/rebuilding-the-corpus.md`](docs/rebuilding-the-corpus.md) | Disaster-recovery runbook to rebuild `tcg_corpus` from committed manifests and originals |
| [`docs/observability.md`](docs/observability.md) | Dated baseline of the 8 telemetry signals, latency budgets, and CI measurements |
| [`docs/security-review.md`](docs/security-review.md) | Dated security audit of upload, isolation, and deployment controls |
| [`docs/market-provider-research.md`](docs/market-provider-research.md) | 13-candidate market-data provider rubric and licensing survey (backs ADR 0006) |
| [`docs/training-image-provenance-research.md`](docs/training-image-provenance-research.md) | 15-source training-image provenance and copyright analysis (backs ADR 0008) |
| [`docs/image-quality-gate-research.md`](docs/image-quality-gate-research.md) | Empirical calibration measurements of the quality gate against real photographs |

### Policies & Live Reference
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — Commits, pull requests, and Definition of Done
- [`SECURITY.md`](SECURITY.md) — Private vulnerability disclosure and security scope
- [`.env.example`](.env.example) — Complete environment variable catalog
- `/docs` on the running API — Live generated OpenAPI reference
