# The HTTP API

The service documents its request and response schemas automatically at
`/openapi.json` and `/docs`. This document captures what a schema cannot carry:
the behavioral contract of each route, what it refuses, caching, rate limits,
and why.

Run it against a local database and object store:

```bash
uv run uvicorn tcg_api.main:app --reload   # API on http://localhost:8000
```

**Contents**
- [Endpoint quick reference](#endpoint-quick-reference)
- [Health and readiness](#health-and-readiness)
- [Catalog, grading reference, and market data](#catalog-grading-reference-and-market-data)
- [Analysis lifecycle](#analysis-lifecycle)
- [Grade feedback](#grade-feedback)
- [Training consent](#training-consent)
- [Rate limiting](#rate-limiting)
- [Which store failed](#which-store-failed)
- [Why an analysis failed](#why-an-analysis-failed)
- [Caching](#caching)
- [Internal annotation surface](#internal-annotation-surface)
- [Container image](#container-image)

## Endpoint quick reference

| Group | Method & Path | Auth / Scope | Rate-Limited | Cache-Control | Purpose |
| --- | --- | --- | --- | --- | --- |
| **Health** | `GET /health` | Public | No | — | Dependency-free liveness & `application_version` |
| **Health** | `GET /readiness` | Public *(prefer internal)* | No | — | Live probe of PostgreSQL, RustFS, Redis |
| **Catalog** | `GET /catalog/version` | Public | No | — | Current published card catalog version |
| **Catalog** | `GET /cards/search` | Public | No | — | Filtered, totally-ordered card search |
| **Catalog** | `GET /cards/{id}` | Public | No | — | Canonical card detail & external IDs |
| **Reference** | `GET /grading-companies` | Public | No | `public, max-age=3600` | Supported companies, grade scales & rule versions |
| **Market** | `GET /cards/{id}/market` | Public | No | `no-store` | Pre-ingested raw & graded prices with age/confidence |
| **Analysis** | `POST /analyses` | Sets `tcg_session` cookie | **Yes** | — | Start an anonymous analysis session |
| **Analysis** | `GET /analyses/{id}` | `tcg_session` cookie | No | — | Poll analysis state, images, reproducibility, failure |
| **Analysis** | `POST /analyses/{id}/images` | `tcg_session` cookie | **Yes** | — | Upload raw front/back photograph (`?side=`) |
| **Analysis** | `POST /analyses/{id}/run` | `tcg_session` cookie | **Yes** | — | Enqueue async CV/ML worker run (`queued`) |
| **Analysis** | `POST /analyses/{id}/confirm-card` | `tcg_session` cookie | **Yes** | — | Confirm catalog card identity (`analyzing`) |
| **Analysis** | `POST /analyses/{id}/economic-configuration` | `tcg_session` cookie | **Yes** | — | Submit SGD costs & compute economics (`completed`) |
| **Analysis** | `GET /analyses/{id}/results` | `tcg_session` cookie | No | `no-store` | Full condition, distributions, market & recommendation |
| **Feedback** | `POST /analyses/{id}/feedback` | `tcg_session` cookie | **Yes** | — | Mint one-time return code (180-day TTL) |
| **Feedback** | `GET /feedback/{code}` | Bearer code | **Yes** | `private, no-store` | Read prediction snapshot by return code |
| **Feedback** | `POST /feedback/{code}` | Bearer code | **Yes** | `private, no-store` | Submit actual issued grade once |
| **Consent** | `GET /training-consent` | Public | No | `public, max-age=3600` | Versioned verbatim training consent text |
| **Consent** | `POST /analyses/{id}/training-consent` | `tcg_session` cookie | **Yes** | `no-store` | Copy photos into corpus & mint withdrawal code |
| **Consent** | `DELETE /training-consent/{code}` | Bearer code | **Yes** | `no-store` | Delete consented photos not yet in a dataset version |
| **Internal** | `GET /internal/annotation/images` | Internal ingress | No | — | Work list of unannotated training images |
| **Internal** | `GET /internal/annotation/images/{id}` | Internal ingress | No | — | Image metadata, sibling views & recorded annotations |
| **Internal** | `GET /internal/annotation/images/{id}/bytes` | Internal ingress | No | `private, no-store` | Stream `original` or `normalized` bytes |
| **Internal** | `POST /internal/annotation/images/{id}/annotations` | Internal ingress | No | — | Append centering or corner/edge/surface markers |

## Health and readiness

`GET /health` reports the service status and the application version. It is
**dependency-free by design** and must stay that way: it answers whether the
process is alive, so acquiring a database or network dependency there would make
a liveness probe fail for a reason liveness is not about. Dependency checks belong
to `GET /readiness`, which answers 200 when the service can serve traffic and 503
with `checks.database = "unavailable"` when it cannot. It checks three things:
PostgreSQL, the object store, and the queue's Redis with a `PING` through the
limiter's own client and its timeouts. `checks.redis` has a third answer,
`not_configured`, for an unset `TCG_API_REDIS_URL` — allowed on the limiter's
terms (ADR 0005), so reported rather than failed; a configured Redis that does
not answer is a dead queue and degrades the service like the other two.

Every response carries an `X-Request-Id`, generated by the service and never
accepted from the client, and every log line the request wrote carries the same
id. Quote it when reporting a failure: it is the join key between what the
browser saw and what the service logged, and it names nothing about the request
itself.

## Catalog, grading reference, and market data

`GET /catalog/version` reports which card catalog the deployment is serving,
`GET /cards/search` finds cards in it, and
`GET /cards/{id}` returns the canonical detail for one card — its name, set, card
number, language, rarity, variant and the external database identifiers recorded
for it. An identifier naming no card answers 404 under the spec §66 taxonomy; it
carries no prices and no card images.

`GET /cards/search` filters on `text`, `game`, `language`, `set_code`,
`card_number` and `variant`, all optional and ANDed, and pages with `limit` and
`offset`. `text` matches a fragment of the printed name without regard to case
and works for Japanese; `card_number` matches as a prefix, so `25`, `025` and
`025/165` all find the card printed `025/165`. Results are ordered by
`(set_code, card_number, variant, id)` — a total order, so paging neither drops
nor duplicates a row. Nothing matching is an empty page, never a 404.

`GET /grading-companies` lists the grading companies the product supports, each
with the exact grades it can issue and the version of its published standard in
force today (spec §23), so a result can be tied back to it. **Render the scale
from what this endpoint returns rather than hard-coding one**: PSA and TAG issue
eighteen grades and no 9.5, BGS issues nineteen and has one, and all three issue
half grades everywhere else — a picker built on a single shared scale misrenders
one of them, and refuses a PSA 8.5. A company added after V1 appears here with no
frontend change at all. The response is slow-moving reference data and says so
with `Cache-Control: public, max-age=3600`. It carries no grading fees: spec §45
makes those configurable economic inputs, so they belong to the economic engine's
configuration rather than to a table here that would go stale quarterly.

`GET /cards/{id}/market` returns what one card is worth: the ungraded price and
every grade every supported company can issue, each carrying spec §38's
`price_confidence` and `price_age`. **Per price, not per response** — a card can
have a raw price from this morning and a PSA 10 price from six weeks ago, and one
number for the pair would hide exactly the gap a user needs to see. Both are
computed when the request arrives rather than stored, which is why this response
alone is sent `Cache-Control: no-store`: a cached body would report an age frozen
at the moment it was built, and spec §38 forbids presenting stale data without
identifying it. Confidence is flat at the provider's own figure for a day, then
falls to a floor above zero at `TCG_API_MARKET_STALE_AFTER_DAYS`; the floor is
above zero because an old price on a thinly traded card is still the only
evidence there is, and reporting it at zero would be indistinguishable from
having none.

**No provider is called during the request** (spec §37). Everything comes from a
market snapshot ingested out of band, and the snapshot's identifier and
`data_version` come back with it — show the date beside the prices, because a
record of a past market is honest where the same figures presented as current are
not. Pass `?snapshot_id=` to re-read exactly what a past analysis saw. A price the
snapshot does not hold is `null` rather than absent, never filled in from another
company and never interpolated: TAG carries no prices at all in V1, and the
response says so eighteen times rather than borrowing PSA's. A price of `0.00` is
a real observation about a card nobody will pay for and is emphatically not the
same thing. Nothing has been ingested yet (waiting on a configured `QuoteSource`,
#52), so today every deployment answers 503 `market_data_unavailable`; that is
also the answer for a `?snapshot_id=` naming a snapshot that was never
generated, at 404, since the request was well formed and the deployment simply
holds no such cut. There is **no price history and no endpoint that lists
snapshots**, deliberately — see
[ADR 0006](adr/0006-the-v1-market-data-provider.md), whose redistribution test is
functional rather than formal.

## Analysis lifecycle

`POST /analyses` starts an analysis. There is no login and no registration:
V1 identifies a user by an anonymous session token only (spec §53), returned in
an HTTP-only cookie that every later call must carry. `GET /analyses/{id}`
reports the state of one, but only to the session that started it — an unknown
identifier, another session's analysis, a missing cookie and an expired one all
answer 404 with the same body, so the endpoint cannot be used to discover which
analyses exist. Sessions expire after `TCG_API_SESSION_TTL_SECONDS`; nothing
about the caller is recorded. **A failed analysis says why** (#265): `failure`
is `null` until the analysis is `failed` and never `null` once it is, carrying
one of two spec §66 codes and a reason from the closed vocabulary under
[Why an analysis failed](#why-an-analysis-failed). It is a stored fact the
worker writes in the same statement as the status — a client reads it and
never infers a reason from `images[]`, and no message or exception text ever
travels with it (spec §54).

`POST /analyses/{id}/images?side=front` uploads one photograph, as the raw
bytes of the request body rather than as a multipart form. That is deliberate:
**no client filename ever arrives**, so spec §55's "sanitize filenames" and
"generate server-side storage paths" are satisfied by construction rather than
by validation, and the byte limit can be applied while the upload is still
arriving. Uploaded images are untrusted input (spec §56), so the file is
accepted only if its **content** — never the type it declares — is a JPEG or a
PNG, if it is within `TCG_API_UPLOAD_MAX_BYTES` and `TCG_API_UPLOAD_MAX_PIXELS`,
and if it decodes. The pixel limit is separate from the byte limit because a
two-kilobyte PNG can declare a bitmap of eleven gigabytes, and it is checked
from the file's header before anything is decoded. EXIF — including GPS — is
removed before the image is stored (spec §54), losslessly: a JPEG is rebuilt
from its own marker segments with the scan copied byte for byte, so the fine
surface detail the condition models read is never re-compressed. The digest
recorded on the row is of the bytes that were stored, not of the bytes that
arrived. A second upload for the same side replaces the first, and the object it
replaced is deleted. The analysis reaches `uploading` on the first photograph
and `uploaded` once both sides have arrived, which is the one state
`POST /analyses/{id}/run` may start from. Every rejection is `invalid_image`
with a message naming the rule and nothing about the decoder.

`POST /analyses/{id}/confirm-card` records which card the user is holding
(spec §20). The card identifier arrives from a client and is therefore not
trusted (spec §55): it is resolved against the catalog before it is written, and
one naming no card is refused with the same `card_not_identified` that
`GET /cards/{id}` answers with. Only an analysis in `awaiting_confirmation` may
take a confirmation, and recording one moves it to `analyzing`. Spec §65's
states move forwards only, so there is no second confirmation and no changing
the card afterwards — both are a 409, and a card chosen in error is corrected by
starting a new analysis. A `failed` analysis answers 409 in the §66 envelope
with the code the row stores — `image_quality_failure` when the gate refused
the photographs, `analysis_failed` otherwise — the stored reason as
`details.reason`, and for the first the refused sides as `details.sides`; the
difference is whether trying again could ever help.

**Why a photograph was refused is on the photograph, not on the failure.**
`images[].findings` carries all eleven of spec §19's conditions, and
`images[].refusal` carries the one thing that is not a condition:
`no_card_found`, when a detector ran and could not locate a card at all, or
`card_in_a_case`, when what it located was a grader's case around a card (#320)
— V1 analyses raw cards, and the case is refused rather than measured as the
card. Either photograph is `unusable` however clean the conditions it could
still check came back, because six of the eleven were never reachable. The
first is the refusal a client can turn into "photograph it again"; the second
into "photograph it out of the case". Null for every photograph
the gate was able to judge. Neither a finding's measurement nor its reason is
served; the words a person reads are the client's, from this vocabulary.

`POST /analyses/{id}/economic-configuration` records the economics of the
decision (spec §45, §46, §43): the six cost line items, the optional acquisition
cost, the companies to compare and the optimization mode. **Every cost field is
optional and the endpoint fills it from the engine's own defaults**, so no
frontend carries a second copy of them — and the amounts that were actually used
come back on the 201, which is where a screen reads them from.

**An absent acquisition cost is not zero.** Omitting it is reported later as
`acquisition_cost_not_supplied`, while `"0.00"` is a real acquisition cost
somebody typed; collapsing the two would answer spec §45's second question with a
figure nobody supplied. Amounts are decimal **strings** in both directions and a
JSON number is refused, because binary floating point cannot represent money the
domain quantises to the cent.

A configuration is accepted **only while the analysis is `analyzing`** — spec
§5's position for this step, which `confirm-card` is what reaches — and **exactly
once**. A second submission is a 409, and the arbiter is a conditional `UPDATE`
rather than the state read before it, so two concurrent submissions cannot both
win. **Recording a configuration completes the analysis**: the same transaction
moves it `analyzing → calculating → completed` and sets `completed_at`, so the
201 and `completed` are one fact. `calculating` is passed through and never
held — like `queued`, a word no row is ever observed in — and `completed` means
every input the results need is recorded, not that a results row exists; the
predictions were stored at the worker's claim and the results are composed on
read. Nothing writes `completed` but this route: a run rests at
`awaiting_confirmation`, `confirm-card` writes `analyzing`, and the second
submission that finds `completed` is the same 409. Spec §44's five recommendation thresholds are **stored and reported but
never accepted**: no client gets to gate its own recommendation. A malformed
request — a negative amount, a selling-fee rate outside `[0, 1]`, an unknown
company, an unknown mode — is FastAPI's own 422, validated by the economic engine
itself; spec §66 has no code for a malformed request and a ninth is not invented
for one.

`GET /analyses/{id}/results` returns the economics and the recommendation (spec
§41, §44, §49). **The two spec §41 figures are separately named and share no
field name**: `incremental_grading_decision` answers "should I grade the card I
own?" and `investment_return` answers "did buying it to grade make money?", with
`incremental_roi` and `investment_roi` beside them. **Nothing is called `roi`
alone and nothing is a cost total** — the two questions have different
denominators ([ADR 0007](adr/0007-roi-and-the-capital-at-risk-basis.md)), and a
shared field name is the conflation §41 forbids. Each figure is present-and-null
beside its own reason string rather than absent, so a client cannot mistake "we
could not compute this" for "we did not try".

The **full** grade distribution travels (spec §2.1), never only an expected
grade, and `reason` is `code`/`figure`/`value`/`threshold` with no message
field — spec §50 forbids an explanation unrelated to the evidence, so the copy is
the frontend's to write from those four fields. The response echoes the analysis's
own spec §57 record, including the market snapshot it was computed against, which
is what ADR 0006 requires the UI to date-stamp. `Cache-Control: no-store`, for
the same reason `GET /cards/{id}/market` is. The body also carries `failure`,
the same stored fact `GET /analyses/{id}` serves, so a results screen holding
this body need not go back for it.

**Every priced figure says how old its prices are** (#262, spec §38). Per
company, `raw_price_age_seconds` is how long before the request the ungraded
price was observed, `graded_price_age_seconds` is the age of the **oldest**
graded price behind that company's figures — the oldest, never a mean, because a
fresh 9 beside a six-week-old 10 is the gap §38 names — and `price_confidence`
is the **weakest** of the age-discounted price confidences the engine was
handed for that company; each of those already entered the figures' own
`confidence` in the engine's way (probability-weighted over the ladder, a floor
for the raw price), so this is reported to show how weak the market side was,
never applied again. Each is `null` when the snapshot held no price of that
kind. `market_snapshot.stale_after_seconds` carries the deployment's staleness
threshold (`TCG_API_MARKET_STALE_AFTER_DAYS`) — the age at which a price's
confidence reaches the floor — so a client says *stale* of an age from that
number on and never owns a threshold of its own. Ages are computed at the
moment of asking, which is the other reason the response is `no-store`.

The route answers on `completed` exactly as it does on `analyzing`: it
composes from the stored pieces and does not care which side of that line it
reads from. Spec §57's record is complete once the analysis is: `analysis_id`
from `POST /analyses`; `application_version`, `model_bundle_version`,
`card_database_version`, `grading_rules_version` and `market_snapshot_id` at
the worker's claim; `economic_configuration_id` from the configuration route;
and the input image hashes from each upload. `market_snapshot_id` is null until
a configured `QuoteSource` ingests prices (#52) and generates a snapshot — the
record says null rather than inventing a cut.

**`companies` and `recommendation` fill in from what the worker stored** (#228).
Once an analysis has an economic configuration and the worker has recorded its
grade predictions, `companies` carries one entry per configured company whose
model predicted — the stored distribution, never one predicted at read time —
priced against the snapshot the analysis recorded, and `recommendation` is the
engine's answer under the stored thresholds, with the weakest photograph's
quality score as spec §44's third confidence source. Until then both are `[]`
and `null`, and that `null` is deliberately not spec §44's
`insufficient_information`: the engine has not declined to recommend, it has
not been asked. A deployment that has never ingested (ADR 0006) still answers
200: every priced figure is present-and-null beside the engine's own reason,
and the recommendation is `insufficient_information` with
`comparison_reason: no_company_can_be_ranked`. A company whose model refused has
no distribution to carry and is not a `companies` entry; it is in `refused`,
keyed by slug with the reason the worker stored (#238), so `companies` and
`refused` together are every configured company. Whenever some other company
could be ranked it also appears in `recommendation.comparison.unranked` beside
the engine's own admissions; when every configured company refused there is no
comparison to carry it, `comparison` is `null` with `no_company_can_be_ranked`,
and `refused` is where each reason lives.

**`condition` is spec §6's condition block** (#245): the neutral assessment the
worker's condition step stored (#187), rehydrated through the domain's own
reader and laid out one level at a time — centering's four ratios, the four
corners and four edges per side, each side's surface findings beside the classes
the analyzer refused to answer for (#185), the derived manufacturing defects,
and the assessment's confidence. Sides, regions and classes are object keys
spelled as the domain spells them (`front`/`back`; `top_left` … `bottom_right`;
`top`/`right`/`bottom`/`left`; §16's class names), and every label and severity
is one of the vocabulary values the OpenAPI schema enumerates, so a client keys
its copy off the schema rather than a list of its own. **Labels and severities only**: no bounding
box, polygon or coordinate of any kind leaves the service, because spec §4
excludes defect visualization from V1 and #175 forbids projecting a coordinate
between the artifact frame and the original photograph. Every refusal in the
tree is the one-key `{"insufficient_information": reason}` object, wherever it
sits — an axis, a side, a ratio or a class — so a client tells an answer from a
refusal by that key's presence and nothing else. "Nothing here" means two
different things: **`condition: null` means the step never ran** (the gate
refused the photographs, or the worker has not reached it), while a step that
ran and declined is a `condition` object whose every axis wears the stored
reason and whose `confidence` is `null` — spec §2.7 makes "insufficient image
quality to assess" a result, not an absence. A stored document that no longer
matches the domain's writer is a 500, never a partial `condition`: a corrupt
record is a failure, not a refusal.

With the V1 heuristic predictors every recommendation is
`insufficient_information` on `grade_confidence_below_threshold`: ADR 0011's
declared confidence of 0.35 sits below the provisional `minimum_grade_confidence`
of 0.50, and the response says so with the value and the threshold rather than
forcing a verdict.

## Grade feedback

`POST /analyses/{id}/feedback` mints spec §68's return code over what this
analysis predicted. The analysis and its predictions are deleted with the
session at seven days and a grading company takes weeks, so the row this
creates is a **copy** — the distributions, the versions that dated them, the
recommendation the user was shown and the catalog card — addressed by a code
rather than by a session. It answers 201 with the code, and **that body is the
only place the code will ever appear**: only its sha256 is stored, no route
returns it again, and it is never written to a log. A lost code is a lost row,
deliberately. Only on `completed`, and once — a second request is a 409,
because the code was shown once and cannot be reproduced. An analysis that
stored no prediction is a 409 too: a label with nothing to compare against
would be useless to spec §67. The row carries **no image, no session, no
analysis identifier and no address**, and expires on its own hundred-and-eighty-day
clock (`TCG_API_FEEDBACK_TTL_SECONDS`) — the one exemption in
[Retention and expiry](retention.md), justified there before the table existed.

`GET /feedback/{code}` and `POST /feedback/{code}` are the way back, and
**neither reads a session cookie**. Weeks later there is none: it has expired,
the tab is closed, and spec §53 forbids the account that would otherwise carry
the identity. The code is the whole of the authorisation — a bearer capability,
which proves somebody was shown it and nothing else. The GET serves the
prediction snapshot; the POST records what the slab actually said, once.
**Unknown, expired, already-answered and not-a-code-at-all are one bare 404** on
both, so a well-formed guess learns nothing a malformed one would not, and a
code is spent by the answer: there is no edit path, and a wrong grade is a new
code from a new analysis. A reported grade is checked against **that company's
scale** — PSA and TAG issue no 9.5 and BGS does — and a grade off the scale is a
422 raised before the code is looked up, so the refusal itself cannot be used to
test whether a code exists. A designation with no grade is a whole answer: PSA
issues `authentic` in place of one. Nothing here retrains anything: §68 puts a
validation step in between, and that step is an operator running
`tcg-review-grade-feedback` by hand.

## Training consent

`GET /training-consent` serves the words a user is asked before a photograph is
kept for training, and the version they are recorded under. **Render them
verbatim beside an unchecked control.** ADR 0008 admits a photograph only where
consent is positively recorded, so a pre-ticked box, a default, or a summary
that dropped a clause would each record a grant nobody made — and its
interpretive rule 1, *silence is not a grant*, binds a document this project
wrote as firmly as anyone else's. Spec §29's `license` for this class **is the
consent text by version**, which is why the text is served rather than kept in
`apps/web`: a client copy is a second answer, free to drift from what a row says
its grantor read. Slow-moving reference data, `public, max-age=3600`, and not
rate-limited — it is the same answer for everybody and carries nothing about
anybody.

`POST /analyses/{id}/training-consent` acts on a yes. It copies the photographs
this analysis stored into the training corpus under spec §29's nine fields,
filled at that moment from the person consenting, with `redistribution_allowed`
**`false`** — and answers 201 with the code that withdraws them. **A copy, not
an exemption:** the photographs the analysis used are still deleted with the
session at seven days, and no retention sweep was taught to skip anything, which
is [Retention and expiry](retention.md)'s rule that a photograph is kept because
a row says so. The code appears in that body and **nowhere else, ever** — only
its sha256 is stored, and it is never logged — because spec §54 deletes the
session that would otherwise identify these photographs, and spec §53 forbids
the account that would replace it. **Once per analysis:** a second request is a
409, since the same bytes cannot enter the corpus twice
(`uq_training_images_sha256`). That constraint is on the bytes rather than on
the analysis, so the identical file consented to twice is also a 409. Declining
sends no request at all, which is what *declining costs nothing* means here:
there is no row recording that somebody said no.

`DELETE /training-consent/{code}` is the way back, and **reads no session
cookie** for `/feedback/{code}`'s reason. It deletes every photograph the code
names, bytes and row together, **except any a published dataset version already
names** — spec §31 makes a version an immutable record of what a model was
trained on, `dataset_members.training_image_id` is `RESTRICT`, and the consent
text says so before anybody agrees to it; those are counted in `kept`.
**Unknown, mistyped and already-withdrawn are one bare 404**, and there is
deliberately **no read route for a code**: one would let somebody holding a
guess find out whether it was real without spending it.

## Rate limiting

The ten limited endpoints — `POST /analyses`, `POST /analyses/{id}/images`,
`POST /analyses/{id}/confirm-card`, `POST /analyses/{id}/run`,
`POST /analyses/{id}/economic-configuration`, `POST /analyses/{id}/feedback`,
`GET /feedback/{code}`, `POST /feedback/{code}`,
`POST /analyses/{id}/training-consent` and `DELETE /training-consent/{code}` —
are rate-limited
per client address (spec §55, which names analysis endpoints *and* image
uploads), `TCG_API_RATE_LIMIT_REQUESTS` per
`TCG_API_RATE_LIMIT_WINDOW_SECONDS`, counted in the same Redis the job queue
runs on so the limit holds across replicas. A throttled request is a 429
carrying `Retry-After`, deliberately outside the spec §66 error envelope —
see [ADR 0005](adr/0005-rate-limiting-the-analysis-endpoints.md). The address is
the socket's unless `TCG_API_TRUSTED_PROXY_COUNT` is set, in which case it is
the address that many hops from the *right* of `X-Forwarded-For` — the one the
deployment's own proxy appended, never a leftmost entry the caller wrote. A 500
`internal_error` — the catch-all's answer to an exception nobody anticipated —
carries CORS headers like every other status, so a browser reads it as a failure
it can classify rather than as a network outage. Polling
`GET /analyses/{id}` is not limited, and neither are the catalog reads.
`GET /feedback/{code}` is the one **read** that is, and the exception is
deliberate: its path parameter is a bearer capability, so a hundred bits of
entropy is what makes a guess worthless and the limiter is what bounds how many
guesses there are. `DELETE /training-consent/{code}` is limited on the same
reasoning, and `GET /training-consent` is not limited at all. With
`TCG_API_REDIS_URL` unset, or Redis unreachable, the limiter lets requests
through rather than refusing them. The OpenAPI schema is at `/openapi.json`
and the interactive documentation at `/docs`. Settings are read from `TCG_API_`-prefixed environment variables or
from `.env` — see [Configuration](../README.md#configuration).

## Which store failed

Spec §66's taxonomy is closed at eight codes, and `provider_error` is the one a
store's unavailability raises. Eight codes cannot say *which* store was down, so
`details.reason` does — and each one is deliberately distinct, because the whole
point of the field is that an operator reading a log can tell a Redis outage from
a Postgres outage without correlating timestamps.

| `details.reason` | Raised when |
| --- | --- |
| `catalog_unreachable` | the catalog reads (`/catalog/version`, `/cards/*`, and `confirm-card`, which resolves against it) |
| `no_catalog_version_registered` | `/catalog/version` with an empty `card_database_versions` |
| `grading_rules_unreachable` | `/grading-companies` — the 503 carries no cache header |
| `analysis_store_unreachable` | any analysis read or write |
| `image_store_unreachable` | the object store, on upload, on the annotation bytes route, and where a consented photograph is copied into the corpus or deleted out of it |
| `job_queue_unreachable` | `POST /analyses/{id}/run` with Redis down or unset — deliberately not the analysis store's reason |
| `market_store_unreachable` | `/cards/{id}/market`, and `/analyses/{id}/results` reading the analysis's snapshot and its prices — deliberately not `market_data_unreachable`, since the market route also raises §66's `market_data_unavailable`, and the two must stay unmistakable in a log |
| `economic_configuration_store_unreachable` | `POST /analyses/{id}/economic-configuration` |
| `dataset_store_unreachable` | the `/internal/annotation` routes, and the two training-consent writes (#148) |
| `feedback_store_unreachable` | the three spec §68 feedback routes (#270) |
| `stored_object_missing` | an annotation row naming bytes the store does not hold — a **500** `internal_error`, not a 503, because two stores disagreeing will not come right on a retry |

One other route puts a different vocabulary on the same field: `confirm-card`'s
409 on a `failed` analysis carries the stored `failure.reason` as
`details.reason` — see [Why an analysis failed](#why-an-analysis-failed).
`image_store_unreachable` (a 503, the store is down now) and
`image_store_unavailable` (a recorded failure, the store was down during the
run) are deliberately different strings.

## Why an analysis failed

`failed` is a state; *why* is a second fact on the same row (#265), served as
`failure: {code, reason}` on `GET /analyses/{id}` and `/results` and as the
`confirm-card` 409. The code is one of two of spec §66's eight — the taxonomy
stays closed ([ADR 0005](adr/0005-rate-limiting-the-analysis-endpoints.md)) — and
the reason is this vocabulary, which lives in `tcg_api.analysis.failures` and
nowhere else; a client keys its copy off these strings exactly. It is chosen
from the exception's *type* where the worker gives up, never its message
(spec §54), and it is never re-derived from the photographs.

| `failure.code` | `failure.reason` | Recorded when |
| --- | --- | --- |
| `image_quality_failure` | `unusable_photograph` | spec §19's gate refused a photograph — the one failure the user can fix |
| `analysis_failed` | `catalog_unavailable` | the catalog could not be read at the claim |
| `analysis_failed` | `grading_rules_unavailable` | the grading rules could not be read at the claim |
| `analysis_failed` | `image_store_unavailable` | the object store could not be read during the run |
| `analysis_failed` | `model_failed` | a grading model *raised* (`GradingCompanyError`), or the stored condition assessment was one the domain refused (`InvalidConditionAssessment`) — a model that declined is a stored refusal in the results, never a failure |
| `analysis_failed` | `job_dead_lettered` | the runner gave up after its retries on something with no name here, the analysis store's own outage included |
| `analysis_failed` | `timed_out` | the run passed its soft time limit (60 s) and was stopped — never retried, because a run that exhausted a minute will exhaust the next one |
| `analysis_failed` | `stalled` | the hourly stall sweep found the analysis still `uploaded` 15 min after its last photograph arrived — the residue of a hard time limit, which kills the worker's child and leaves no exception to record |

## Caching

Caching follows from what a body claims rather than from how expensive it was to
build. `GET /grading-companies` is `public, max-age=3600` — slow-moving reference
data. `GET /cards/{id}/market` and `GET /analyses/{id}/results` are `no-store`,
because both report a freshness figure computed at the moment of asking, and a
cached body would report an age frozen when it was built. The annotation bytes
are `private, no-store`, and so are the two `/feedback/{code}` routes — a bearer
capability travels in that path, and a shared cache holding the body would
answer for whoever asked next. `POST /analyses/{id}/training-consent` and
`DELETE /training-consent/{code}` are `no-store` for that reason too: one hands
back a code and the other names what somebody consented to. `GET
/training-consent` is the second `public, max-age=3600` body, and its version is
what makes that safe — different words are a different version, so a cached body
cannot misrepresent what a later row says its grantor agreed to. Everything else
sends no cache header at all.

## Internal annotation surface

`/internal/annotation` is **not part of spec §64**. §64's endpoints are the
consumer product; this is the internal surface `apps/annotation` reads — a work
list of training images nobody has annotated, one image with the other views of
the same physical copy, and the bytes themselves. It lives in this application
because spec §7 says not to create unnecessary microservices in V1, and a second
FastAPI application would duplicate the session, error-envelope and migration
wiring in order to enforce a boundary the deployment already enforces
([ADR 0009](adr/0009-the-dataset-store-as-a-database-domain.md)). It appears in
this OpenAPI schema because that is the only sanctioned way a TypeScript
application learns an API shape
([ADR 0001](adr/0001-language-boundaries-in-the-monorepo.md)). **Neither of those
is what keeps it internal**: the `/internal` prefix is what an ingress rule
matches, and the tool is not routable from the public origin.

An image is *awaiting annotation* when it carries neither a defect marker nor a
centering measurement. Both tables are checked rather than one, because spec
§30's eleven features are split across two of them — an image somebody has
measured but not marked has been worked on, and putting it back in the queue
would invite a second, contradictory reading of the same card. The total falls
as annotations land, so a page boundary moves under a client that is annotating
while it pages; that is stated in the schema rather than hidden.

The bytes come back from `…/bytes`, which reads them through ADR 0002's
`ObjectStorage` port and streams them, with `Cache-Control: private, no-store`.
**The service streams rather than minting a signed URL, which is a deliberate
departure from what the issue asked for.** Two reasons: a presigned URL names the
host the *service* reaches the store on, which inside the local Compose network
is `storage:9000` and resolves for nobody with a browser; and a signed URL is a
bearer credential nobody can revoke, which is a poor thing to hand out for a
training photograph when ADR 0008 makes withdrawal a right the corpus has to
honour. Streaming from a route already behind its own ingress is less to get
wrong. Nothing outside `packages/shared` has ever called `signed_download_url`,
and this did not change that.

`POST /internal/annotation/images/{id}/annotations` records one annotator's work
on one image, in one transaction. **One image per request**, and that is the rule
rather than a convenience: a marker belongs to the image whose artifact its
coordinates are fractions of, and the viewer can be showing the other side of the
same physical copy. **Append-only**, so there is no edit endpoint and there will
not be one — `trg_image_annotations_immutable` refuses an `UPDATE`, a correction
is a new annotation, and the current view of a corner is the newest row for it.

**The annotator and the timestamp are the service's.** Spec §30 asks that both be
recorded automatically rather than typed, so the request carries neither: the
annotator comes from `TCG_API_ANNOTATOR_ID` and the timestamp from the row's
default. Sending an `annotator_id` is **refused rather than ignored**, because a
client that believes it set one is worse off than a client that is told it cannot
— and spec §53's restraint, which the column's `^[a-z0-9][a-z0-9_-]*$` CHECK makes
structural, is not something anybody should be able to think they circumvented.

The three marker kinds are three request shapes discriminated on `kind`, so
§14's, §15's and §16's label lists reach the OpenAPI document — and therefore
`apps/annotation` — as three separate vocabularies. An edge can be `rough_cut`
and a corner cannot; a surface names no region at all, because §16 names no
positions and a surface defect's position is its bounding box. Only the surface
shape carries `representation` — which frame its coordinates are fractions of,
`normalized` or `original` — required with no default; a corner or edge naming
one is refused, since theirs is always the artifact (#175, ADR 0010).

**Claims about the artifact need the artifact.** A centering ratio, a corner or
edge bounding box, and a surface annotation declaring `normalized` are all
claims about the standardized artifact, so against a photograph no card was
located in they mean nothing: sending one for an image whose `has_artifact` is
false is a **409**. A corner or edge marker with no box is still accepted there,
because its region names its position — refusing the whole request would strand
such an image at the head of the work list for ever — and so is any surface
marker declaring `original`: the photograph always exists, and ADR 0010 makes it
the one frame that resolves §16's fine defect classes (#175). An annotation
recording nothing at all is a 422, since it would take the image off the work
list having said nothing.

`GET /internal/annotation/images/{id}` reports every annotation and measurement
already recorded, oldest first and **not collapsed to a current reading**: a
surface has as many defects as it has, so no one rule fits all three kinds. The
work list excludes an annotated image, so this endpoint is the only way one is
seen again.

`?representation=normalized` is the standardized artifact an annotation's
coordinates are fractions of; `?representation=original` is the photograph. Asking
for an artifact that was never stored is a **404 rather than a substitution**: the
detail endpoint has already said which representation exists, and quietly serving
the photograph instead would hand a client a frame whose coordinates mean nothing.
An unknown image is a bare 404 outside the §66 envelope, on
`GET /analyses/{id}`'s reasoning — none of the eight codes means "not found", and
the taxonomy stays closed at eight. A row naming bytes the store does not hold is
a 500 `internal_error` with `details.reason` of `stored_object_missing`, not a
503: two stores disagreeing will not come right on a retry.

## Container image

The image is built from the repository root, because `services/api` is a member
of the uv workspace and cannot be resolved without it:

```bash
docker build -f infrastructure/docker/api.Dockerfile -t tcg-api:dev .
docker run --rm -p 8000:8000 tcg-api:dev
```

The same image is what the local stack runs, both as the `api` service and as
the one-shot `migrate` service that applies the migrations before the API is
allowed to start.
