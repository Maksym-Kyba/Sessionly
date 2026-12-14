# Proposed API Contract

## Status

Routes and payloads in this document are **PROPOSED** unless a section says they are implemented.
The psychologist OAuth/session endpoints, public profile, availability, and Booking Phase A and B
flows, including the authenticated psychologist profile update, are implemented on the backend
branch. Of the payment routes, only the development-only mock payment endpoint is implemented
(Payments Phase 2); webhook and payment-status routes remain proposals. Product rules in
`PRODUCT_SPEC.md` remain authoritative.

Base path proposal: `/api/v1`. JSON is used unless a route redirects to an OAuth provider. Times
are RFC 3339 timestamps in UTC. IDs are opaque strings in examples.

The approved MVP scope includes Google Calendar synchronisation and the AI scheduling assistant;
they may be implemented in later MVP milestones. This contract currently focuses on identity,
booking and payment endpoints. Their detailed endpoints remain **PROPOSED** and are not specified
here.

## Identity and verification

### Psychologist Google OAuth

- `GET /api/v1/auth/google/start` — redirect to Google consent with a CSRF-protected `state`.
- `GET /api/v1/auth/google/callback?code=...&state=...` — exchange the authorization result,
  create or locate the psychologist identity, then establish an application session.
- `POST /api/v1/auth/logout` — invalidate the current psychologist session.
- `GET /api/v1/accounts/me` — return the authenticated psychologist profile.
- `PATCH /api/v1/accounts/me` — partially update the authenticated psychologist's display name
  and scheduling time zone.

**Implemented callback/session behavior:** set a secure, HttpOnly session cookie and redirect to
the configured, allowlisted frontend URL. The implementation uses an opaque server-side session token
whose SHA-256 hash is stored in the database, with a seven-day absolute expiry. Multiple sessions
are allowed. OAuth state and nonce are one-use, PKCE uses S256, and the Google ID token is verified
server-side. OAuth state is also bound to a short-lived HttpOnly browser cookie; callbacks that
arrive from a different browser are rejected. Existing accounts are never linked by email; a
matching email without a linked Google subject returns a generic `account_unavailable` callback
result. No password or alternate psychologist login endpoint is proposed.

`GET /api/v1/accounts/me` returns the psychologist profile and a session-bound `csrf_token`. Cookie
authenticated POST/PUT/PATCH/DELETE requests, including logout, profile updates, and availability
changes, must send that value in `X-CSRF-Token` and an allowed `Origin`. The session cookie is
HttpOnly; local HTTP uses
`SameSite=Lax` with `Secure=false`, while HTTPS deployments use `Secure=true`. The default
production cookie name uses the `__Host-` prefix, `Path=/`, and no `Domain` attribute. If frontend
and backend are cross-site in production, the deployment must explicitly use `SameSite=None` and
HTTPS; this requires frontend confirmation.

**Implemented profile update behavior:** the request body accepts either or both fields; omitted
fields remain unchanged. Explicit `null` values and unknown fields are rejected. `display_name` is
trimmed and must contain 1–200 characters. `time_zone` is trimmed, must be a valid IANA time-zone
identifier, and must be no longer than 64 characters. An empty object is a no-op. Changing the time
zone reconciles future generated availability slots in the same transaction.

Request example:

```json
{
  "display_name": "Dr. Example",
  "time_zone": "Europe/Kyiv"
}
```

The response uses the same shape as `GET /api/v1/accounts/me`:

```json
{
  "public_id": "psych_123",
  "display_name": "Dr. Example",
  "email": "psychologist@example.test",
  "time_zone": "Europe/Kyiv",
  "csrf_token": "session-bound-csrf-token"
}
```

### Client email verification

- `POST /api/v1/email-verifications` — request a one-time link. Return the same generic `202`
  response for a known or unknown psychologist and for rate-limited requests.
- `POST /api/v1/email-verifications/consume` — consume the token extracted by the frontend from
  the emailed link and return a one-time, 30-minute booking verification grant.

Request example:

```json
{
  "email": "client@example.test",
  "psychologist_public_id": "psych_123"
}
```

Generic response example:

```json
{
  "status": "accepted"
}
```

Consume request and response examples:

```json
{
  "token": "one-time-link-token"
}
```

```json
{
  "status": "verified",
  "booking_verification_token": "short-lived-booking-token",
  "expires_at": "2026-11-15T12:30:00Z",
  "psychologist_public_id": "psych_123"
}
```

`psychologist_public_id` is resolved from the consumed verification record and its associated
psychologist. The consume request accepts only the one-time token; any client-supplied psychologist
identifier is ignored and never determines the response scope. Invalid, expired, or consumed tokens
return the same generic error without a psychologist identifier.

Implemented behavior: verification links and booking verification grants expire after 30 minutes.
Tokens are generated with 256 bits of randomness, only SHA-256 hashes are stored, and each link and
grant can be consumed once. The link token is placed in the URL fragment (`#token=...`) so browsers
do not send it to frontend servers or include it in HTTP request logs. The frontend extracts the
fragment and submits it in the POST body; GET requests never consume tokens. Email requests are
limited to three per email per hour and one hundred per psychologist per hour; link consumption is
limited to 300 requests per minute application-wide. The local development
sender captures links in process memory for tests and does not expose them through an API route.
If delivery is not configured or the sender reports an operational error, the endpoint returns a
generic `503` without persisting the new token. Clients do not receive accounts or persistent
sessions.

## Public psychologist profile

- `GET /api/v1/psychologists/{public_id}` — return the public booking-page profile.

Current response example (values shown as null because profile terms vary or no future slots exist):

```json
{
  "public_id": "psych_123",
  "display_name": "Dr. Example",
  "time_zone": "Europe/Kyiv",
  "session_duration_minutes": null,
  "price_minor": null,
  "currency": null
}
```

`session_duration_minutes`, `price_minor`, and `currency` are returned only when all future
published availability slots share the same values; otherwise all three fields are `null`. This
uses availability data without inventing a profile-wide rate. The frontend should display each
slot's own values when the profile fields are null. Whether the profile response should use this
nullable shape or omit profile-level terms entirely remains a frontend/API contract question.

## Availability

- `GET /api/v1/psychologists/{public_id}/availability?from=...&to=...` — public list of
  bookable slots and display information.
- `GET /api/v1/accounts/me/availability-rules` — list the authenticated psychologist's rules.
- `POST /api/v1/accounts/me/availability-rules` — psychologist creates an availability rule.
- `PUT /api/v1/accounts/me/availability-rules/{rule_id}` — psychologist updates an availability
  rule.
- `DELETE /api/v1/accounts/me/availability-rules/{rule_id}` — retire a rule.

All availability-rule routes require the authenticated psychologist. The delete operation is
**PROPOSED** as a soft retirement: stop generating future slots and withdraw unbooked future slots,
while preserving slot records associated with active holds or confirmed appointments. It must not
cancel, delete or otherwise change confirmed bookings. The behavior for active holds is to preserve
their slot records and let the booking module manage their lifecycle.

**PROPOSED rule request body** (used by both `POST` and full-replacement `PUT`):

```json
{
  "weekday": 0,
  "local_start": "09:00:00",
  "local_end": "12:00:00",
  "session_duration_minutes": 50,
  "break_minutes": 10,
  "price_minor": 120000,
  "currency": "UAH",
  "valid_from": "2026-11-16",
  "valid_until": null
}
```

`weekday` is **PROPOSED** as Monday `0` through Sunday `6`; rule times are local wall-clock times
in the psychologist profile's IANA time zone. Rules generate materialized slots for the next 30
local calendar days. Price is represented in integer minor units with an ISO 4217 currency code.
**UAH is the only supported currency in this milestone.**
`break_minutes` is an optional break after each session, from `0` to `240` minutes, with a default
of `0`. Slots start every `session_duration_minutes + break_minutes` minutes, and each slot lasts
exactly `session_duration_minutes`; for example, 50 minutes with a 10-minute break produces slots
at 09:00–09:50, 10:00–10:50 and 11:00–11:50. A `POST` without `break_minutes` stores `0`. A `PUT`
without `break_minutes` keeps the stored break, so that clients that predate the field do not reset
it; a `PUT` with an explicit `break_minutes` value, including `0`, replaces it.
Rule deletion retires the rule and withdraws its future unbooked slots; slot records remain in the
database so later booking records are not removed or changed.

**PROPOSED validation:** a session must fit entirely within its same-day rule interval. Active
rules for the same weekday and intersecting date ranges cannot overlap in local time unless their
weekly schedule, duration, break and price are identical. Identical rules are deduplicated during slot
materialization; different overlapping rules or slots are rejected with `409`. Overnight rules are
not supported by this proposal because their recurrence weekday/date semantics are unspecified.

**PROPOSED operational detail:** the public availability `GET` refreshes the psychologist's
materialized 30-day slot horizon before returning currently published slots. The refresh is
idempotent and serialized with rule changes.

Response example:

```json
{
  "psychologist_id": "psy_123",
  "time_zone": "Europe/Kyiv",
  "slots": [
    {
      "id": "slot_456",
      "starts_at": "2026-11-20T09:00:00Z",
      "ends_at": "2026-11-20T10:00:00Z",
      "price_minor": 150000,
      "currency": "UAH",
      "state": "available"
    }
  ]
}
```

Whether slot duration, currency and price are represented this way is **PROPOSED**.

## Booking

**Phase A status:** the database model, internal Booking Module API, 15-minute hold and exclusion
constraint are implemented. **Phase B status:** client email verification, public hold creation,
access-token retrieval and booking reads are implemented as described below. Booking does not
process payments; the development-only mock payment route is provided by the Payments Module
(see [Payments](#payments)).

The internal `booking.api.create_hold(session, slot_id)` creates a `HELD` reservation with the
selected slot's appointment interval, duration, price, and currency copied as immutable booking
snapshots. It uses the PostgreSQL clock for `created_at` and sets `hold_expires_at` exactly 15
minutes later. A database exclusion constraint prevents overlapping `HELD` or `CONFIRMED` bookings
for the same psychologist; intervals are half-open `[start, end)`, so adjacent appointments are
allowed. Creation first transitions that psychologist's expired holds to `EXPIRED` in the same
transaction.

Public hold creation consumes a valid booking verification grant before calling the internal
`create_hold` operation. The grant is scoped to the psychologist and verified email. Email
verification occurs before hold creation; it never extends or resets a hold. Every hold therefore
gets the full 15 minutes from its own database creation timestamp.

### Public client booking endpoints

`POST /api/v1/bookings` requires `Idempotency-Key` (16–128 characters) and the following body:

```json
{
  "slot_id": "b9e421ae-5b3a-43fc-84ec-c871e63318af",
  "booking_verification_token": "one-time-verified-grant",
  "client_name": "Олена Коваль",
  "expected_price_minor": 120000,
  "expected_currency": "UAH"
}
```

The first successful response is `201 Created` and includes the immutable appointment snapshot,
`HELD` status, `hold_expires_at`, and an opaque `client_access_token`. The access token is returned
only in this response; only its hash is stored. The response uses `Cache-Control: no-store` and
contains no client email. `client_name` is optional for compatibility, at most 200 characters, and
stored with whitespace collapsed; a blank value is stored as no name. The public booking page always
sends it. An idempotent replay keeps the name stored by the first request. The name is sensitive
client data and is never logged. The response still returns
`payment_stage: "awaiting_payment_integration"`, introduced before the Payments Module existed.
Aligning this field with the mock payment route is pending a decision by the Booking Module owner
(PR #21 review); until then clients should rely on `status` and the payment response. The Booking
Module itself provides no public payment or confirmation route.

Replaying the same idempotency key and slot returns `200 OK` with the same booking and original
deadline and `idempotent_replay: true`. If the replay uses the same still-valid consumed grant, the
response has `client_access_token: null`. If the client supplies a fresh grant, the server verifies
that it belongs to the booking's email and psychologist, then rotates the access token and returns
the new token. A different slot with the same key returns `409`; a grant for another email is
rejected. Raw idempotency keys are not stored. A client that lost the original response can
re-verify the email and replay the same key and slot to recover the booking ID and a new access
token. The server never stores a plaintext token to reconstruct it.

`GET /api/v1/bookings/{booking_id}` returns appointment status and snapshot values to either a
client presenting `Authorization: Bearer <client_access_token>` or the psychologist who owns the
booking and has a valid OAuth session. It never returns the client email or access token. Client
access tokens expire 90 days after issue, can be recovered by re-verifying the email, and only the
latest issued token remains valid. Responses use `Cache-Control: no-store`. A missing, invalid, or
expired client token receives the same `404` booking response.

`POST /api/v1/bookings/{booking_id}/access-token` recovers a lost credential. Its body contains a
fresh one-time `booking_verification_token`; its email and psychologist scope must match the booking.
The endpoint consumes the grant, replaces the stored token hash and returns a new token and expiry.
The previous client access token is immediately invalidated.

`expected_price_minor` and `expected_currency` are the price terms the client confirmed. They are
optional for compatibility, but must be sent together (`422` otherwise); the booking pages always
send them. The slot's current terms are compared while the slot row is locked, in the transaction
that creates the hold. If they differ, no hold is created, the verification grant is not consumed,
and the response is `409` with a structured detail that the frontend matches by `code`:

```json
{
  "detail": {
    "code": "booking_terms_changed",
    "message": "The slot price changed; confirm the new price",
    "price_minor": 150000,
    "currency": "UAH"
  }
}
```

`POST /api/v1/bookings` returns `409 slot_unavailable` for an unavailable/withdrawn slot or an
overlap, `409 booking_terms_changed` as described above, `409` for an idempotency-key mismatch,
and `400` for an invalid or expired verification grant. Verification-link consumption and recovery reject invalid, expired, consumed, or
out-of-scope tokens with a generic `400`. Public booking and credential responses are not cached.

The internal payment integration API, used by the Payments Module:

- `booking.api.get_payable_booking(session, booking_id)` returns the amount, currency, and deadline
  only while the booking is still payable; values come from the booking snapshot.
- `booking.api.confirm_held_booking(session, booking_id, payment_result)` returns
  `CONFIRMED`, `ALREADY_CONFIRMED`, `EXPIRED`, or `NOT_CONFIRMABLE`. The same payment reference is
  required for `ALREADY_CONFIRMED`. Confirmation checks the hold against the database clock while
  holding the psychologist and booking locks. It does not accept an amount or currency from the
  caller. Late results leave the booking expired and unconfirmed.

`get_payable_booking` returns a `PayableBooking` value with `booking_id`, `amount_minor`, `currency`,
and `hold_expires_at`. The payment module supplies a `PaymentResult` value containing
`payment_reference` (a stable provider/mock reference, at most 255 characters; nullable for failed
results; surrounding whitespace is trimmed) and `succeeded` (boolean). It must not supply an amount
or currency. Only a verified provider event or trusted development mock may be passed to the internal
confirmation API; an untrusted client request is not evidence of payment. The payable response is a
snapshot, not a promise that the hold will remain active while
the external payment is underway; confirmation always rechecks the deadline. A failed result returns
`NOT_CONFIRMABLE` and leaves a still-live hold unchanged. A late result returns `EXPIRED`; the
Payments Module records that payment for manual review. Reusing a reference already assigned to a
different booking returns `NOT_CONFIRMABLE`. The reference is globally unique in Booking storage.

The payment timestamp authority remains unresolved. For this phase, confirmation is accepted only
if the hold is still active when the booking confirmation transaction performs its database-time
check.

These functions accept the shared SQLAlchemy `Session`. They start and commit a transaction when
called with no active transaction; otherwise they join the caller's transaction. A caller that
passes an active transaction owns its commit or rollback. The lock order is psychologist, then
availability slot, then booking rows for hold creation; confirmation locks psychologist, then the
booking row.

- `POST /api/v1/bookings` — atomically expire applicable stale holds, claim a non-overlapping
  interval, and create a hold that expires exactly 15 minutes after database creation time.
- `GET /api/v1/bookings/{booking_id}` — retrieve booking/payment progress using the client bearer
  token returned by booking creation or an authenticated psychologist session.
- `GET /api/v1/accounts/me/bookings` — list bookings for the authenticated psychologist.

### Psychologist dashboard bookings

`GET /api/v1/accounts/me/bookings` requires a valid psychologist session cookie. It returns only
bookings whose `psychologist_id` matches that session. No CSRF token is required for this `GET`.
The response is `Cache-Control: no-store`. Query parameters are `limit` (default `20`, range
`1`–`100`), `offset` (default `0`, range `0`–`100000`), and optional `from`. `from` must be a
timezone-aware ISO 8601 datetime; UTC timestamps may use a trailing `Z`. When provided, the endpoint
includes only bookings with `starts_at >= from` (the boundary is inclusive). Malformed or
timezone-naive values return `422`.

Example, including all psychologist bookings starting at or after the UTC boundary, with the second
page of up to 20 matching bookings:

```http
GET /api/v1/accounts/me/bookings?from=2026-11-18T12%3A00%3A00Z&limit=20&offset=20
```

Bookings are ordered by `starts_at` ascending, then `id` ascending for deterministic ties. `total`
counts all bookings belonging to the authenticated psychologist that match `from`, before applying
`limit` and `offset`. Without `from`, the endpoint retains its existing behavior and returns the
psychologist's full booking history. A `HELD` booking whose `hold_expires_at` has passed is
represented as `EXPIRED` in this response, consistent with the single-booking read.

Response example:

```json
{
  "items": [
    {
      "id": "6e88d567-aeca-477d-a84b-243401925480",
      "status": "CONFIRMED",
      "starts_at": "2026-11-18T12:00:00Z",
      "ends_at": "2026-11-18T12:50:00Z",
      "client_name": "Олена Коваль",
      "client_email": "client@example.test",
      "session_duration_minutes": 50,
      "price_minor": 120000,
      "currency": "UAH",
      "created_at": "2026-11-15T12:00:00Z"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

`client_name` and `client_email` are the values already stored on the booking and are returned only
to the psychologist who owns that booking. Each is `null` if it is not stored, for example
`client_name` for bookings created before the name was requested. The listed appointment, duration and
price values come from the immutable booking snapshots. An empty page uses the same shape with
`items: []` and `total: 0` when the psychologist has no bookings.

Create request (the `idempotency_key` is sent in the `Idempotency-Key` header):

```json
{
  "slot_id": "b9e421ae-5b3a-43fc-84ec-c871e63318af",
  "booking_verification_token": "one-time-verified-grant",
  "client_name": "Олена Коваль"
}
```

Success response (assuming database creation time `2026-11-15T12:00:00Z`):

```json
{
  "id": "6e88d567-aeca-477d-a84b-243401925480",
  "status": "HELD",
  "slot_id": "b9e421ae-5b3a-43fc-84ec-c871e63318af",
  "starts_at": "2026-11-18T12:00:00Z",
  "ends_at": "2026-11-18T12:50:00Z",
  "session_duration_minutes": 50,
  "price_minor": 120000,
  "currency": "UAH",
  "created_at": "2026-11-15T12:00:00Z",
  "hold_expires_at": "2026-11-15T12:15:00Z",
  "client_access_token": "opaque-high-entropy-token-returned-once",
  "client_access_token_expires_at": "2027-02-13T12:00:00Z",
  "idempotent_replay": false,
  "payment_stage": "awaiting_payment_integration"
}
```

These endpoint and lifetime details are technical implementation choices for Phase B. No client
account is created.

A competing request for the same slot or any overlapping time for the same psychologist receives
`409 slot_unavailable`. Adjacent appointments where one ends exactly when the next starts are
allowed under the **PROPOSED** half-open interval convention `[start, end)`. A successful response
must not promise that a payment confirmed after `hold_expires_at` will confirm the booking.

**PROPOSED concurrency contract:** simultaneous requests that overlap cannot both return a held
booking. When a hold reaches its deadline, a new request must be able to expire it and create a
replacement without an intermediate race in which both holds are active or the expired hold blocks
reservations indefinitely.

## Payments

Payments Phase 2 implements a persisted, development-only mock payment endpoint. No production
payment provider is integrated, and the mock never moves real money. Items marked **PROPOSED** have
not been approved by the team.

### Development mock payment

- `POST /api/v1/bookings/{booking_id}/payments/mock` — simulate a payment for a held booking.

**Availability.** The route is active when `MOCK_PAYMENTS_ENABLED` is `true`, or when it is unset
and `APP_ENV=development`. Otherwise every request, including an unauthenticated one, returns
`404`. The route is excluded from the published OpenAPI document because it is not part of the
public API (agreed for the MVP in the PR #21 review). The deployed demonstration
(`APP_ENV=production`) may set `MOCK_PAYMENTS_ENABLED=true` only for a controlled demonstration
and must set it back to `false` afterwards: while it is enabled, any client holding a booking
token can confirm that booking without paying.

**Authorization.** The client presents the booking's client access token, using the same
convention as `GET /api/v1/bookings/{booking_id}`:

```http
Authorization: Bearer <client_access_token>
Idempotency-Key: <16-128 characters, generated by the client>
```

The Payments Module verifies the token through `booking.api.get_client_booking` before any new
attempt or replay. A missing or malformed header returns `401`; an invalid or expired token, or an
unknown booking, returns `404` so that booking existence is not disclosed.

**Request.** The body accepts only `result`, which is `success` or `failure`. Unknown fields such as
`amount_minor`, `currency` or `price_minor` are rejected with `422`. The amount and currency always
come from the booking snapshot returned by `booking.api.get_payable_booking`.

```json
{"result": "success"}
```

**Response.** `201` for a new attempt and `200` when the same request is repeated with the same
idempotency key. Responses are sent with `Cache-Control: no-store`.

```json
{
  "payment_id": "6f8e2c1a-0d4b-4c55-9f1e-2b7a9c3d4e5f",
  "booking_id": "2ae2f82b-96d7-44d2-a393-bead9c3ae441",
  "payment_status": "succeeded",
  "booking_decision": "CONFIRMED",
  "amount_minor": 120000,
  "currency": "UAH",
  "provider": "mock",
  "provider_reference": "mock_3f9a6c0e5b2d4a7f8e1c9b0a6d5e4f3c",
  "created_at": "2026-11-18T10:00:00Z",
  "updated_at": "2026-11-18T10:00:00Z",
  "idempotent_replay": false
}
```

`payment_status` is `succeeded`, `failed` or `manual_review`. `booking_decision` is the booking
module's confirmation outcome, or `null` when booking was not asked (a failed payment) or could not
answer. A payment confirmed after the hold expired returns `"payment_status": "manual_review"` and
`"booking_decision": "EXPIRED"`; the booking stays expired and is never confirmed automatically.

| Booking decision after a successful charge | Payment status |
|---|---|
| `CONFIRMED` | `succeeded` |
| `ALREADY_CONFIRMED` (same payment reference) | `succeeded` |
| `EXPIRED` | `manual_review` |
| `NOT_CONFIRMABLE` | `manual_review` |
| confirmation error | `manual_review` with `booking_decision: null` |

**Errors.**

| Status | `detail` | When |
|---|---|---|
| `401` | `Booking access is required` | Missing or malformed `Authorization` header |
| `404` | `Booking not found` | Invalid or expired client token, or unknown booking |
| `404` | `Not Found` | Mock payments are disabled |
| `409` | `Idempotency key was already used for a different request` | Same key, different booking or result |
| `409` | `Another payment for this booking is still being processed` | A pending attempt exists for the booking |
| `409` | `A previous payment for this booking requires manual review` | A new key is used while a payment for the booking awaits manual review |
| `409` | `Booking is not available for payment` | Booking expired, already confirmed or otherwise not payable |
| `422` | `Booking cannot be paid` | Booking amount is not payable through the gateway (for example, `0`) |
| `422` | validation details | Invalid body or `Idempotency-Key` header |

**Idempotency and retries.** Repeating a request with the same key returns the recorded payment
without charging again. If an earlier attempt with that key was interrupted before it finished, the
retry resumes that attempt. A different key for a booking that is already confirmed is rejected
before any charge.

**Manual review blocks further charges.** Once any payment for a booking is recorded as
`manual_review`, every new attempt for that booking (a new idempotency key) is rejected with
`409` before the gateway is called, even if the booking is still `HELD`. This prevents a second
charge when a successful charge could not be confirmed, for example because booking confirmation
failed or timed out. Repeating the original request with the original key still returns the
recorded `manual_review` payment with `200`. The check runs under the same per-booking lock that
records `manual_review`, so concurrent attempts cannot pass it. Manual review is never cleared
automatically and no refund is issued automatically; no resolution workflow is implemented yet.
A client who still wants an appointment books it again, which creates a new booking.

### Future endpoints (**PROPOSED**)

- `POST /api/v1/payments/webhooks/{provider}` — production provider callback; provider name,
  signature scheme and exact payload are unresolved.
- `GET /api/v1/bookings/{booking_id}/payment-status` — return payment and review state.

Which timestamp establishes that a payment was confirmed before or after hold expiry remains
unresolved pending team approval. The current implementation accepts a payment only if the hold is
still active when booking's confirmation transaction performs its database-time check; this
contract does not define a provider timestamp as authoritative. Manual review may conclude that a
refund is needed; refunds remain manual.

## Google Calendar

**Implemented.** One-way synchronisation: Sessionly creates a secondary calendar named "Sessionly"
in the psychologist's Google account and adds each confirmed booking to it. The only scope
requested is `https://www.googleapis.com/auth/calendar.app.created`, so Sessionly cannot read any
other calendar. Google busy times do not affect availability. All endpoints require the
psychologist session cookie; when the server has no calendar configuration, `GET /connection`
returns `available: false` and the other endpoints return `503`.

### `GET /api/v1/calendar/google/connect`

Creates a consent transaction (state, PKCE verifier and a browser-binding cookie, valid for ten
minutes) bound to the signed-in psychologist and redirects to Google with `access_type=offline`.

### `GET /api/v1/calendar/google/callback`

Consumes the transaction before checking the result, so a cancelled or replayed consent cannot be
completed later. The transaction must belong to the psychologist of the current session and match
the browser-binding cookie. On success it exchanges the code, requires the calendar scope to be
granted, creates the Sessionly calendar in the psychologist's time zone, stores the encrypted
refresh token and adds already confirmed upcoming sessions in the background. It always redirects
with `303` to `FRONTEND_CALENDAR_RETURN_URL` with either `calendar=connected` or
`calendar_error=` `cancelled`, `failed`, `session` or `unavailable`. Reconnecting creates a new
calendar and adds all upcoming confirmed sessions to it.

### `GET /api/v1/calendar/connection`

```json
{
  "available": true,
  "status": "ACTIVE",
  "calendar_name": "Sessionly",
  "connected_at": "2026-11-22T10:00:00Z"
}
```

`status` is `NOT_CONNECTED`, `ACTIVE` or `NEEDS_RECONNECT`. `NEEDS_RECONNECT` means that Google
rejected the refresh token or the Sessionly calendar was deleted; no further Google calls are made
until the psychologist reconnects. While `ACTIVE`, the request also retries, in the background,
any confirmed session that was not added yet.

### `DELETE /api/v1/calendar/connection`

Requires the CSRF header. Removes the connection and revokes the Google token (best effort).
Returns `204`, or `404` when nothing is connected. The calendar and the events already added stay
in Google.

### Event content and synchronisation

- Title `Консультація · Sessionly`, a short description, start and end time in the psychologist's
  time zone. No client name, email or booking token is sent to Google.
- The Google event ID is the booking UUID in hexadecimal form, so repeated inserts are idempotent
  (`409` from Google counts as success). A booking is recorded as synchronised only after Google
  accepts it.
- A successful mock payment that confirms a booking schedules synchronisation after the response.
  It never affects the payment or the booking: temporary Google failures are retried later.
- Cancellation and rescheduling are arranged directly with the psychologist, so events are not
  updated or removed automatically.

## Direct-contact cancellation and rescheduling

Clients contact the psychologist directly to cancel or reschedule. A client requesting
cancellation at least 24 hours before the session is eligible for a manual refund handled by the
psychologist. Exceptions and operational recordkeeping are unresolved. There is no client
cancellation endpoint and no rescheduling endpoint.

### `POST /api/v1/accounts/me/bookings/{booking_id}/cancel`

**Implemented.** Lets the psychologist record a cancellation agreed with the client. Requires the
psychologist session cookie and the CSRF header.

- Only the psychologist's own `CONFIRMED` booking whose session has not started can be cancelled.
  The booking becomes `CANCELLED` with `cancelled_at`; its interval is free for new holds at once.
- `200` with the booking in the dashboard format. Repeating the request for an already cancelled
  booking also returns `200`.
- `404` for an unknown booking or a booking of another psychologist; `409` for a held, expired or
  already started booking.
- The payment stays recorded; any refund is manual. No email is sent to the client. The event is
  removed from the psychologist's Sessionly calendar in Google after the response.
- **PROPOSED** decisions open for review: cancellation of started sessions and of held bookings is
  not allowed, and the client is informed by the psychologist rather than by email.

## Proposed error envelope

```json
{
  "error": {
    "code": "slot_unavailable",
    "message": "This time slot is no longer available."
  }
}
```

Candidate status codes: `400` invalid input, `401` missing/invalid psychologist session,
`403` forbidden, `404` missing resource, `409` slot conflict or idempotency conflict, `422` invalid
state transition, `429` rate limit, and `5xx` unexpected service failure. These mappings are
**PROPOSED**.

## Proposed concurrency test scenarios

These are test cases to implement later; this document adds no test code.

- Two simultaneous requests for the same slot: exactly one hold succeeds; the other receives
  `409 slot_unavailable`.
- Two simultaneous requests for different, partially overlapping intervals belonging to the same
  psychologist: at most one active hold succeeds.
- Two adjacent intervals for the same psychologist: both holds may succeed because `[start, end)`
  ranges that only touch at an endpoint do not overlap.
- A new request racing with an expired hold and no other overlapping active appointment: the
  expired hold is atomically transitioned out of the active state and one replacement hold succeeds;
  no stale active hold blocks it indefinitely.
- A payment confirmation racing with expiry and a replacement hold: either timely confirmation wins
  and the overlapping replacement conflicts, or expiry/replacement wins and a late payment remains
  under review. The old booking and replacement cannot both become active, and a late payment never
  confirms the expired booking.

## Open contract decisions

- Production email provider and its deployment configuration/credentials mechanism.
- Currency/amount representation beyond the implemented initial UAH availability values.
- Production payment provider, webhook authentication and payment/refund lifecycle.
- Whether late-payment review is exposed to clients, psychologists, or both.
- Whether the current 90-day client access-token lifetime should be changed after frontend review.
- Which payment timestamp is authoritative at hold expiry; this is explicitly unresolved pending
  team approval.
