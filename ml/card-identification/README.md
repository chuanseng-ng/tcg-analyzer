# `ml/card-identification`

Matches a normalized card image against the canonical catalog.

A low-confidence match is never used silently — the user must confirm the
identification before analysis proceeds.

**Status in V1:** Unbuilt placeholder. The V1 consumer workflow pauses at
`awaiting_confirmation` and lets the user search and confirm the card directly
against the canonical catalog (`POST /analyses/{id}/confirm-card`). Automated
visual/OCR candidate generation will populate this package in a future release.
