# Documentation Index (`docs/`)

The root [`README.md`](../README.md) is the front page: what the product is, the
visual architecture overview, V1 scope, prerequisites, and the one-command local
stack. Everything deeper lives here, grouped by audience.

## Start Here — Architecture & Contracts

| Document | Contents |
| --- | --- |
| [`architecture.md`](architecture.md) | Master rule, domain & pipeline diagrams, invariants, immutability, and V1 boundary |
| [`analysis-pipeline.md`](analysis-pipeline.md) | Stage-by-stage CV/ML pipeline (detection, quality gate, normalization, condition, grading) and worker bounds |
| [`api.md`](api.md) | Behavioral contract for all 24 HTTP endpoints — what each refuses, why, caching, and rate limiting *(live schemas live at `/openapi.json` and `/docs`)* |
| [`adr/`](adr) | Architecture Decision Records — one numbered, immutable file per settled design decision ([template](adr/template.md)) |

## Development, Database & Operations

| Document | Contents |
| --- | --- |
| [`development.md`](development.md) | Host-based workflows for web, annotation, object storage, Celery background jobs, beat sweeps, and structured logs |
| [`database.md`](database.md) | Alembic migrations, schema registry, catalog & grading-rule seeds, all operator CLIs, and `integration`/`network` test markers |
| [`retention.md`](retention.md) | Spec §54 retention policy: 7-day expiry, documented exemptions, objects-before-rows sweeps, and manual verification |
| [`v1-trial-setup.md`](v1-trial-setup.md) | Running V1 for a user trial: local look vs. hosted production overlay, tester journey, and operator monitoring |

## ML Pipeline & Dataset Corpus

| Document | Contents |
| --- | --- |
| [`model-training-and-testing.md`](model-training-and-testing.md) | End-to-end corpus loop from photograph to graded outcome, Wilson sample-size math, evaluation harnesses, and unbuilt stages |
| [`rebuilding-the-corpus.md`](rebuilding-the-corpus.md) | Disaster-recovery runbook for a lost `tcg_corpus`: restore from committed manifests, re-normalize, and verify with `--regenerate` |

## Point-in-Time Audits & Research *(Dated Records — Append Only)*

> [!NOTE]
> The documents below are dated point-in-time records rather than living manuals. Historical findings are preserved intact; updates are appended as dated notes or new ADRs.

| Document | Contents |
| --- | --- |
| [`observability.md`](observability.md) | Dated baseline of spec §67's eight signals, latency budgets, and first CI measurements |
| [`security-review.md`](security-review.md) | Dated review of spec §55 and §56 security requirements against the tree, with verdicts and follow-up issues |
| [`image-quality-gate-research.md`](image-quality-gate-research.md) | Spec §19's quality gate measured empirically against real corpus photographs |
| [`market-provider-research.md`](market-provider-research.md) | Three-pass market-data provider rubric, 13-candidate survey, and licensing determinations (backs ADR 0006) |
| [`training-image-provenance-research.md`](training-image-provenance-research.md) | Three-pass training-image provenance rubric and 15-source copyright determinations (backs ADR 0008) |

## Visual Assets & Root Policies

- [`assets/`](assets) — SVG application icon (`icon.svg`) and README architecture infographics (`pipeline-infographic.svg`, `invariants-infographic.svg`).
- [`CONTRIBUTING.md`](../CONTRIBUTING.md) — Pull request rules, Conventional Commits, and Definition of Done.
- [`SECURITY.md`](../SECURITY.md) — Private vulnerability disclosure process and security scope.
