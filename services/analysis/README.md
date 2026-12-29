# `services/analysis`

Orchestrates the analysis pipeline: image-quality gate, card detection,
perspective correction, condition representation, then the per-company grading
predictors.

Long-running inference runs as a background job and never blocks an HTTP
request. Uploaded images are untrusted input — this worker runs isolated, with
minimal privileges, and never executes files from upload directories.

In V1, worker orchestration runs as a separate container process out of
`services/api/src/tcg_api/analysis/` (via the `worker` `uv` extra) so the job
runner cannot drift from the API that enqueues it. This package remains the
reserved logical boundary for future service extraction (spec §7).
