# `services/market-data`

Serves pre-ingested market snapshots to the rest of the system.

**Never calls an external provider during a user request.** Reads only what
`services/ingestion` has already written. Distribution name is
`tcg-market-data-service` to avoid colliding with the `tcg-market-data` package.

In V1, pre-ingested market snapshots and routes live inside
`services/api/src/tcg_api/market/` and `services/api/src/tcg_api/routers/market.py`
so V1 avoids premature microservices. This package remains the reserved logical
boundary for future extraction (spec §7).
