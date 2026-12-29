# Development

The host-based workflows. They are the faster loop for a focused change, and
they are what CI runs — the Compose stack in the
[README](../README.md#run-the-whole-thing) is the one-command alternative.

**Contents**
- [The web application](#the-web-application)
- [The annotation tool](#the-annotation-tool)
- [Docker images](#docker-images)
- [Object storage](#object-storage)
- [Background jobs](#background-jobs)
- [Logs](#logs)

Start only what a workflow needs:

```bash
docker compose -f infrastructure/local/docker-compose.yml up -d --wait postgres storage
docker compose -f infrastructure/local/docker-compose.yml run --rm storage-init
```

## The web application

```bash
pnpm install
pnpm --filter @tcg/web dev     # http://localhost:3000
pnpm --filter @tcg/web test
pnpm --filter @tcg/web build
```

The browser journey (`apps/web/e2e/`) runs against the whole Compose stack
rather than `pnpm dev`, because it needs the real worker behind the API:

```bash
docker compose -f infrastructure/local/docker-compose.yml up -d --wait
docker compose -f infrastructure/local/docker-compose.yml exec -T api tcg-seed-catalog
docker compose -f infrastructure/local/docker-compose.yml exec -T api tcg-seed-grading-rules
pnpm --filter @tcg/web exec playwright install chromium   # once
pnpm --filter @tcg/web e2e
```

It is the same journey `services/api/tests/test_anonymous_journey.py` drives
through the endpoints, walked through the screens at a 375 px viewport; a
failed test leaves a trace under `apps/web/test-results/`.

The app reads `NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000`),
validated by `lib/env.ts`. Next reads env files from the app directory, so for
`pnpm dev` copy `apps/web/.env.example` to `apps/web/.env.local`. The root
`.env` is what a host-run process reads (`uv run uvicorn`, the CLIs); the
Compose stack reads the `.env` beside `infrastructure/local/docker-compose.yml`
and nothing else — see [Logs](#logs) for the one setting most often overridden
there.

## The annotation tool

```bash
pnpm install
pnpm --filter @tcg/annotation dev     # http://localhost:3001
pnpm --filter @tcg/annotation test
pnpm --filter @tcg/annotation build
```

Spec §30's internal tool. Same stack as the web application, same lint config
and test runner — one toolchain, deliberately. It reads a running `services/api`
at `NEXT_PUBLIC_API_BASE_URL`, and Next reads env files from the app directory,
so copy `apps/annotation/.env.example` to `apps/annotation/.env.local` for a
bare `pnpm dev`.

There is nothing to look at until a corpus exists. Ingest a card and produce the
artifact the tool shows:

```bash
uv run tcg-ingest-training-images --front front.jpg --back back.jpg --source first_party --acquisition-method photographed_before_submission --license "owned outright" --commercial-use-allowed --derivative-use-allowed --acquired-at 2026-08-01T10:00:00+08:00
uv run tcg-normalize-training-images
```

**It is not a public surface.** The tool reads `/internal/annotation`, and
[ADR 0009](adr/0009-the-dataset-store-as-a-database-domain.md) makes its
isolation a deployment question: the `/internal` prefix is what an ingress rule
matches, and the tool is served from an origin the public one does not route to.
Running it on :3001 beside the web application locally is a convenience, not a
statement about where it belongs — and there is no authentication, because V1
excludes accounts and an internal tool on a private network is the shape this
repository already assumes.

## Docker images

```bash
docker build -f infrastructure/docker/api.Dockerfile -t tcg-api:dev .
docker build -f infrastructure/docker/worker.Dockerfile -t tcg-worker:dev .
docker build -f infrastructure/docker/web.Dockerfile -t tcg-web:dev .
docker build -f infrastructure/docker/annotation.Dockerfile -t tcg-annotation:dev .
```

The API and worker images are production-shaped already — they run `uvicorn` and
`celery` as a deployment would. The two Next images carry **two stages**:

| Target | Runs | Who runs it |
| --- | --- | --- |
| `development` | `next dev` | the Compose stack above, and the file sync |
| `production` | the built `.next/standalone` server, as `tcg` | a deployment |

The commands above name no `--target`, and neither does either Compose service,
so both get `development` — it is the **last** stage in each file for exactly
that reason, and `tests/test_compose_stack.py` asserts the ordering. Ask for the
other shape:

```bash
docker build --target production -f infrastructure/docker/web.Dockerfile -t tcg-web:prod .
docker build --target production -f infrastructure/docker/annotation.Dockerfile -t tcg-annotation:prod .
```

`NEXT_PUBLIC_API_BASE_URL` is a **build argument** there rather than an
environment variable, because Next inlines `NEXT_PUBLIC_*` into the browser
bundle when it builds: a production image is built per deployment, and nothing
inlined this way may ever be a secret.

```bash
docker build --target production --build-arg NEXT_PUBLIC_API_BASE_URL=https://api.example.com -f infrastructure/docker/web.Dockerfile -t tcg-web:prod .
```

`output: "standalone"` in each app's `next.config.mjs` is behind
`NEXT_OUTPUT_STANDALONE`, which only the Dockerfile sets: producing that tree
recreates pnpm's symlinked store inside the output, and creating a symlink on
Windows needs a privilege an ordinary account does not have, so unconditionally
the `pnpm … build` above would fail on a Windows host. See
[ADR 0003](adr/0003-the-local-development-stack.md) and its 2026-09-07 addendum.

## Object storage

Uploaded card images live in S3-compatible object storage — RustFS locally, any
S3-compatible provider in a deployment. The application never talks to either
directly: it goes through the `ObjectStorage` port in `packages/shared`, so the
provider is replaceable ([ADR 0002](adr/0002-object-storage-behind-a-port.md)).

The same `up` that starts PostgreSQL starts RustFS and creates the bucket:

```bash
docker compose -f infrastructure/local/docker-compose.yml up -d --wait

export TCG_API_STORAGE_ENDPOINT_URL=http://localhost:9000
```

The browser console is on <http://localhost:9001>. `down -v` discards the
`storage-data` volume along with the database's, so the next `up` starts from an
empty bucket.

Two rules matter more than the configuration:

- **Storage keys are generated server-side, always.** `generate_key` takes no
  filename argument, so a client-supplied name cannot reach a storage path
  (spec §55). An original filename may be kept as metadata via
  `sanitise_filename`, and never as a path.
- **Signed URLs are short-lived and scoped to one object.** A signed URL is a
  bearer credential nobody can revoke, so the only bound on its misuse is
  `TCG_API_STORAGE_SIGNED_URL_TTL_SECONDS`.

Tests that need a live store are marked `object_storage` and skip when
`TCG_API_STORAGE_ENDPOINT_URL` is unset. They are separate from `integration`
because the two need different services:

```bash
uv run pytest -m object_storage   # requires the store to be running
```

One module needs both. `services/api/tests/test_anonymous_journey.py` drives an
anonymous analysis through every endpoint — real photographs into the store,
the real worker reading them back, the results at the end — and carries both
markers, so it runs only where PostgreSQL and the store are both reachable:

```bash
docker compose -f infrastructure/local/docker-compose.yml up -d --wait postgres storage
docker compose -f infrastructure/local/docker-compose.yml run --rm storage-init
export TCG_API_DATABASE_URL=postgresql+asyncpg://tcg:tcg@localhost:5432/tcg
export TCG_API_STORAGE_ENDPOINT_URL=http://localhost:9000
uv run alembic upgrade head
uv run pytest -m "integration and object_storage"
```

It seeds only idempotent rows and deletes its own sessions and objects
afterwards, so it is safe to point at a developer's `tcg` database. It refuses
`tcg_corpus`, as every integration test does.

## Background jobs

Analysis is asynchronous: `POST /analyses/{id}/run` hands the work to a Celery
worker over Redis and answers `queued` at once, because inference takes far
longer than an HTTP request should (spec §8). Progress is polled through
`GET /analyses/{id}`, which reports one of spec §65's nine states — `queued` is
an acknowledgement rather than a state, and no analysis ever holds it.

The same `up` starts Redis and the worker. The worker runs the same application
with a different command, from an image of its own — the API's plus the `worker`
extra (13 packages: `pillow-heif` and all 12 active `tcg-ml-*` packages,
bringing in OpenCV):

```bash
docker compose -f infrastructure/local/docker-compose.yml logs -f worker
```

### Worker invariants

Five properties are load-bearing rather than incidental, and each has a test:

- **The API image does not contain OpenCV.** The worker decodes untrusted
  photographs; the API answers HTTP. `tcg_api.analysis.jobs` imports the
  pipeline's wiring inside the function that runs a job rather than at module
  scope, because the API imports that module to enqueue — moving it to the top
  of the file is a tidy-up that stops the API container from starting.

- **The worker accepts JSON and nothing else.** A Celery worker willing to
  deserialize pickle from a broker an attacker can write to is arbitrary code
  execution. `task_serializer`, `result_serializer` and `accept_content` are all
  pinned, and none of them may ever gain `pickle`.
- **The broker is authenticated, even locally.** There is no default
  `TCG_API_REDIS_URL`; a deployment sets `rediss://` with credentials.
- **A repeat delivery is a no-op.** Delivery is at-least-once, and a run claims
  its analysis with a conditional `UPDATE` whose `WHERE` clause names the states
  the move is legal from — so a duplicate job finds nothing to do, and two
  workers cannot both claim one analysis.
- **A dead-lettered job records the job id, the analysis id, the error and the
  attempt count — and nothing else.** Analysis payloads reference photographs of
  somebody's card and their surroundings; keeping one indefinitely so a job
  nobody re-drives could be re-driven is not a trade this project makes (spec
  §54).

### Scheduled Celery beat tasks

The worker runs **Celery beat embedded** with five periodic tasks (all defined
in `services/api/src/tcg_api/analysis/jobs.py`):

| Task | Cadence | Purpose |
| --- | --- | --- |
| `tcg_api.analysis.purge_expired` | Hourly | Deletes expired sessions' S3 objects first, then cascades DB rows ([`retention.md`](retention.md)) |
| `tcg_api.analysis.sweep_stalled` | Hourly | Marks analyses still `uploaded` >15 min after last photo as `failed` / `stalled` ([`analysis-pipeline.md`](analysis-pipeline.md#bounding-a-run)) |
| `tcg_api.analysis.sweep_orphans` | Hourly | Deletes unreferenced S3 objects under expired day prefixes |
| `tcg_api.feedback.sweep_expired` | Hourly | Deletes `grade_feedback` rows past their 180-day TTL |
| `tcg_api.market.ingest` | Daily (18:00 UTC) | Ingests market quotes & cuts an immutable snapshot (records `skipped` until `#52` configures a live `QuoteSource`) |

Run the analysis sweeps on demand:

```bash
celery --app tcg_api.analysis.worker call tcg_api.analysis.purge_expired
celery --app tcg_api.analysis.worker call tcg_api.analysis.sweep_stalled
celery --app tcg_api.analysis.worker call tcg_api.analysis.sweep_orphans
```

## Logs

Every line the API and the worker write is one structlog event, rendered as
JSON by default (`TCG_API_LOG_FORMAT=json`, the `Settings` default, and what
the Compose stack ships). A developer who wants the coloured console rendering
opts in with `TCG_API_LOG_FORMAT=console` — in the root `.env` for a host-run
process, and in the `.env` beside `infrastructure/local/docker-compose.yml` for
the stack, which is the only file Compose reads. Nothing forces `console` any
more; JSON is what an operator gets from `docker compose logs`.

### Correlation IDs

Every line carries `event`, `level`, `logger` and an ISO `timestamp`. Two ids
join lines into stories, bound once and merged into every line by structlog's
contextvars:

- **`request_id`** — on every line a request writes, generated by the API and
  echoed as `X-Request-Id`, never accepted from the client. The request's own
  line is `api.request_completed`: `method`, `route` (the template,
  `/analyses/{analysis_id}` — never the path, which names a user's analysis),
  `status` and `duration_ms`. A 404 has `route: null`.
- **`analysis_id` and `job_id`** — on every line a worker run writes. The run's
  own lines are `analysis.step_completed` (`step` ∈ `versions`, `gate`,
  `condition`, `grading`, with `duration_ms`), `image.assessed` per side
  (`side`, `cached`, `duration_ms` — the cache-hit rate is a count over
  `cached`), and `analysis.job_finished` (`outcome` ∈ `awaiting_confirmation`,
  `failed`, and `total_ms` for the whole task). A run that dies is
  `analysis.dead_lettered`, joinable by `analysis_id` since #266.

### Telemetry signals (spec §67)

What spec §67 asks the product to track, and where each is read from:

| Signal | Event | Field |
| --- | --- | --- |
| analysis latency | `analysis.step_completed` | the sum of `duration_ms` over a run's steps (claim → `awaiting_confirmation`) |
| image-processing latency | `image.assessed` | `duration_ms`, beside `cached` |
| ML inference latency | `analysis.step_completed` | `duration_ms` where `step` is `condition` or `grading` |
| market-data latency | `market.prices_ingested` | scheduled via `#54`; emits `market.ingestion_skipped` until `#52` configures a live `QuoteSource` |
| failure rates | `analysis.job_finished`, `analysis.dead_lettered` | `outcome`, `reason` |
| provider errors | `api.error`; `analysis.job_retrying`, `analysis.dead_lettered` | `code` = `provider_error`, per `route` through the request id; `error` (the exception's type, never its message) |
| model confidence | `analysis.grades_predicted`, `economics.results_computed` | `model_confidence`, `distribution_confidence` — per company; the model's certainty, never a probability of a grade |
| analysis completion rate | `economics.configuration_recorded`, `analysis.queued` | one over the other in the same window — the worker never writes `completed` (#244), so `analysis.job_finished` cannot carry this |

The budgets those numbers are held to, and the first measurement of each, are
[`observability.md`](observability.md)'s, not this one's.

### Querying a single analysis in logs

One analysis, end to end, off the shipped stack — the first command's output
piped into the second, which keeps the id's lines and reduces each to what
matters:

```bash
docker compose -f infrastructure/local/docker-compose.yml logs --no-log-prefix api worker
```

```bash
grep '"analysis_id": "<id>"' | jq -c '{timestamp, event, request_id, step, side, cached, duration_ms, outcome, reason}'
```

The first line is `analysis.queued`, carrying the `request_id` of the `POST
/analyses/{id}/run` that queued it — and with it, that request's
`api.request_completed`. Then `analysis.step_completed` four times with a
duration each, `image.assessed` twice, and `analysis.job_finished` with the
outcome and the total; or `analysis.dead_lettered` with the reason.

What is never on a line: a storage key, a URI, a coordinate, a grade
distribution, an amount, or a measurement of the photograph (spec §54). A
confidence is one number about the model.

