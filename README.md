# Sessionly

Booking, payments and scheduling for independent psychologists.

**Live demo:** <https://13-48-32-89.sslip.io>

Sessionly is developed as a team project for the Object-Oriented Analysis and Design course
at the Ukrainian Catholic University.

## Overview

Sessionly helps independent psychologists publish available hours and lets clients book and pay
for sessions without creating client accounts. Psychologists sign in exclusively with Google
OAuth. Clients verify their email through a one-time link before booking.

## Problem

Psychologists often manage appointments manually through messaging apps, phone calls,
spreadsheets or separate calendar applications. This leads to:

- time spent coordinating suitable dates and times;
- double bookings and scheduling conflicts;
- missed or unpaid appointments;
- repetitive communication with clients.

## Target Users

- **Psychologists:** independent psychologists in Ukraine who manage their own appointments
  without an administrator and authenticate through Google OAuth.
- **Clients:** people who book through a psychologist's personal booking link; clients do not
  have Sessionly accounts.

## Features

- **Psychologist access:** Google OAuth sign-in and profile setup.
- **Availability:** psychologists set available hours, session length and price.
- **Email verification and booking:** clients verify their email with a one-time link, choose a
  free slot, and receive a 15-minute hold while completing payment.
- **Payment and confirmation:** development supports mock payments without personal banking API
  tokens. A valid payment confirmed before the hold expires can confirm the appointment.
  A payment confirmed after hold expiry never automatically confirms the booking; it requires
  manual review and may require a manual refund. The production payment provider is not finalized.
- **Cancellation and rescheduling:** clients contact the psychologist directly. The psychologist
  can cancel an upcoming confirmed session in the dashboard, which frees the time for new bookings
  and removes the Google Calendar event. A client who requests cancellation at least 24 hours
  before the scheduled session is eligible for a refund, handled manually by the psychologist.
- **Dashboard:** psychologists see upcoming appointments and their statuses.
- **Google Calendar integration:** a psychologist can connect Google Calendar in the profile.
  Sessionly then creates a separate calendar named "Sessionly" in their Google account and adds
  every confirmed session to it. Sessionly cannot read the psychologist's other calendars, so
  Google busy times do not affect availability.
- **AI scheduling assistant (MVP, later milestone):** suggests a time based on booking history and
  availability, and drafts an invitation message for the psychologist to review.

## Technology Stack

| Technology | Purpose |
|---|---|
| Next.js, React | Frontend |
| Python, FastAPI | Backend and business logic |
| PostgreSQL | Database |
| SQLAlchemy, Alembic | Data access and schema migrations |
| Docker Compose | Local development environment |
| Google OAuth | Psychologist sign-in |
| Mock payments | Development payment flow; production provider TBD |
| Google Calendar API | MVP calendar synchronisation (later milestone) |
| OpenAI API | MVP AI scheduling suggestions and message drafts (later milestone) |

## Repository Structure

```
Sessionly/
├── backend/             # FastAPI application, production Dockerfile, models, migrations, tests
├── frontend/            # Next.js application
├── infra/               # Terraform deployment configuration
├── docs/                # Product, API and database design documents
├── docker-compose.yml   # Local development environment
├── .env.example         # Template for environment variables
├── AGENTS.md            # Repository-wide agent guidance
└── README.md
```

## Architecture

The backend is a **modular monolith**: a single FastAPI application with a single PostgreSQL
database, divided into modules with clear boundaries.

| Module | Responsibility |
|---|---|
| `accounts` | Psychologist Google OAuth identity and profile |
| `availability` | Available hours, session length, price and published slots |
| `booking` | Holds, booking statuses and appointment lifecycle |
| `payments` | Payment attempts, mock development flow and future provider boundary |
| `calendar` | Google Calendar connection; adds confirmed sessions to a Sessionly calendar |
| `notifications` | One-time email verification links and booking notifications |
| `assistant` | AI scheduling suggestions (MVP, later milestone) |

Modules communicate only through each module's public interface (`api.py`) and never access
another module's tables. Within a module, code is layered as router → service → repository.
Proposed endpoints and data structures are documented in `docs/API_CONTRACT.md` and
`docs/DATABASE_DESIGN.md`; unapproved technical details are labeled **PROPOSED**.

### Key Product Rules

- A booking hold expires exactly 15 minutes after creation. Expired holds must not block
  reservations indefinitely; expiration and a replacement hold must be concurrency-safe and atomic.
- Holds and confirmed appointments for the same psychologist must not overlap. The concrete
  PostgreSQL mechanism is **PROPOSED** in `docs/DATABASE_DESIGN.md`.
- Payment confirmation after hold expiry must never automatically confirm the expired booking. The
  payment goes to manual review and may require a manual refund. The authoritative payment timestamp
  remains unresolved pending team approval.
- A client requesting cancellation at least 24 hours before the session is eligible for a
  psychologist-handled manual refund. Cancellation and rescheduling are arranged directly with the
  psychologist; exceptions and operating details are still open questions.
- All timestamps are stored in UTC; each psychologist has a time zone in their profile.
- Client data is sensitive: personal data is not logged and secrets are never committed.

## Getting Started

### Prerequisites

- Git
- Python 3.12 or newer and [uv](https://docs.astral.sh/uv/)
- Node.js 20 or newer and npm
- Docker and Docker Compose

### Quick Start

Run each long-running command in its own terminal, from the repository root.

```bash
# 1. Environment and database
cp .env.example .env
# Keep the sample values for local development, or update the database credentials and URL together.
docker compose up -d db

# 2. Backend API on http://localhost:8000
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --no-access-log

# 3. Frontend on http://localhost:3000 (in a second terminal)
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. The sample values in `.env.example` are enough to start both
applications; psychologist sign-in and real verification emails need the extra settings in
[Configuration details](#configuration-details). See [`frontend/README.md`](frontend/README.md)
for frontend scripts and structure.

If you change `POSTGRES_USER`, `POSTGRES_PASSWORD` or `POSTGRES_DB` in `.env`, update the
credentials in `DATABASE_URL`, `DATABASE_URL_DOCKER` and `TEST_DATABASE_URL` to match.

The frontend calls the backend at `http://localhost:8000` by default. To use another backend URL,
set `NEXT_PUBLIC_API_URL` in `frontend/.env.local`, not in the root `.env`.

| Service | Address |
|---|---|
| Frontend | http://localhost:3000 |
| Backend health | http://localhost:8000/health |
| Backend API documentation | http://localhost:8000/docs |
| PostgreSQL | `localhost:15432` |

Stop PostgreSQL with `docker compose down`. To remove its persistent local data as well, run
`docker compose down -v`.

### Run the Tests

Backend tests run against an isolated temporary PostgreSQL database:

```bash
cd backend
uv sync --group dev
uv run --group dev pytest
```

The test database fixture creates and drops a uniquely named database using the configured
`TEST_DATABASE_URL` credentials. The PostgreSQL role therefore needs permission to create
databases. The test fixture never connects to or modifies the configured application database.

Check the frontend with `npm run lint` and `npm run build` in `frontend/`.

### Try the Booking Flow Locally

1. Sign in as a psychologist with Google (requires the OAuth settings below).
2. Open "Доступність" on the dashboard and add working hours, session length and price.
3. Copy the client link from the "Профіль" card and open it in another browser.
4. Choose a slot, enter an email and open the verification link from the email.
5. Confirm the booking and pay with the mock payment on the booking page.

With the default `EMAIL_PROVIDER=development`, verification emails are kept in backend memory for
tests and are not delivered, so step 4 needs Gmail delivery configured as described below. Mock
payments are enabled automatically when `APP_ENV=development`; set `MOCK_PAYMENTS_ENABLED=true` or
`false` to override this. Production keeps them disabled by default; the deployed demo enables
them explicitly, as described in [`infra/README.md`](infra/README.md), and no real money moves.

### Configuration Details

#### Psychologist Sign-in

To enable psychologist Google sign-in locally, configure a Google OAuth web client with the exact
redirect URI `http://localhost:8000/api/v1/auth/google/callback`. Set `GOOGLE_CLIENT_ID`,
`GOOGLE_CLIENT_SECRET`, `OAUTH_STATE_ENCRYPTION_KEY`, and `CSRF_SECRET_KEY` in the untracked `.env`
file. Generate the encryption key from `backend/` with:

```bash
uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Generate `CSRF_SECRET_KEY` with `uv run python -c 'import secrets; print(secrets.token_urlsafe(32))'`.

Keep the local frontend redirect allowlist from `.env.example`; configured success and error URLs
must match an allowlist entry exactly. OAuth login returns HTTP 503 until configured. There is no
development authentication bypass.

#### Google Calendar

The integration is optional and is hidden until it is configured. It reuses the sign-in OAuth web
client. In Google Cloud Console:

1. Enable the **Google Calendar API** for the project.
2. Add the scope `https://www.googleapis.com/auth/calendar.app.created` to the OAuth consent
   screen. It only allows Sessionly to create its own secondary calendars and manage events in
   them. While the app is in *Testing* status, only listed test users can connect, and Google
   expires their refresh tokens after seven days; the profile then asks to reconnect.
3. Add the redirect URI `http://localhost:8000/api/v1/calendar/google/callback` to the web client.

Then set `GOOGLE_CALENDAR_REDIRECT_URI`, `CALENDAR_TOKEN_ENCRYPTION_KEY` (a separate Fernet key,
generated as above) and `FRONTEND_CALENDAR_RETURN_URL` as in `.env.example`, and add the return URL
to `FRONTEND_AUTH_REDIRECT_ALLOWLIST`.

A confirmed session is added right after the payment response. Sessions that could not be added,
for example during a Google outage, are retried when the psychologist next opens the profile page.
Events contain only the session time, never client data. Disconnecting revokes Google access but
leaves the calendar and its events in the psychologist's Google account.

#### Client Email Verification and Booking

Client booking verification uses one-time links. In local development, the default email sender
captures verification URLs in process memory for tests; it does not expose a public link-inspection
endpoint. The frontend verification page should read the token from the URL fragment, remove it from
browser history, and POST it to `/api/v1/email-verifications/consume`. Configure
`CLIENT_VERIFICATION_LINK_BASE_URL` to that frontend page and set a unique
`CLIENT_VERIFICATION_SECRET_KEY` for each environment. The `.env.example` value is only a local
placeholder. Email links and booking-verification grants expire after 30 minutes; client booking
access tokens expire after 90 days and can be replaced after re-verifying the email.

After verification, the frontend sends `POST /api/v1/bookings` with the one-time booking-verification
token and an `Idempotency-Key` header. The response creates a 15-minute hold and returns a one-time
client access token. The client then pays with `POST /api/v1/bookings/{booking_id}/payments/mock`,
authorised by that token; the amount always comes from the booking. A payment that succeeds after
the hold has expired, or that cannot confirm the booking, goes to manual review instead of
confirming it. See `docs/API_CONTRACT.md` for the full contract.

#### Email Delivery

For the November 2026 demo, production email uses a dedicated Gmail account through SMTP STARTTLS.
The account must have 2-Step Verification and an available App Password. Use the account's exact
Gmail address as `GMAIL_SMTP_USERNAME`; store the App Password in the ignored `infra/email.env`
file on the server. Docker Compose passes that file only to the backend container. Never put real
credentials in Git, an image, or application logs. Production selects Gmail only when configured;
otherwise the sender fails closed and verification requests return a generic service-unavailable
response. If Gmail reports a timeout after accepting a message, the committed verification token
remains usable. Resends keep existing unexpired links valid; successfully consuming any link
invalidates its outstanding siblings for that email and psychologist. The configured verification
URL must use HTTPS in production.

For a local real-email smoke test, set `EMAIL_PROVIDER=gmail_smtp`, `GMAIL_SMTP_USERNAME`, and
`GMAIL_APP_PASSWORD` in the untracked root `.env`. Keep the default `EMAIL_PROVIDER=development` to
use the in-memory test sender. See [`infra/README.md`](infra/README.md) for dedicated Gmail account
setup and production deployment instructions.

#### Database

The local PostgreSQL service is available at `127.0.0.1:15432` and maps to port `5432` inside
the container. `DATABASE_URL` in `.env` is for a backend process running on the host. If the
backend runs as a Docker Compose service, configure it with
`postgresql+psycopg://sessionly:sessionly_local@db:5432/sessionly`; `db` is the Compose service name.
Apply schema changes with `uv run alembic upgrade head` before starting the backend.

## Deployment

The production target is one AWS EC2 instance running Docker Compose, with Caddy for HTTPS and
Terraform configuration under `infra/`. See [`infra/README.md`](infra/README.md) for step-by-step
instructions on creating the server, configuring it and deploying a release.

The backend uses a seven-day absolute session lifetime and an HttpOnly cookie. HTTPS deployments
must set `APP_ENV=production` and `SESSION_COOKIE_SECURE=true`; production config validation also
requires HTTPS callback, CORS, and frontend redirect URLs. `SameSite=Lax` is the default and works when frontend and
backend are same-site. Cross-site hosting requires `SameSite=None; Secure`, credentialed CORS for
the exact frontend origin, and frontend agreement on CSRF handling. The production deployment in
`infra/` serves the frontend and the backend from one HTTPS origin through Caddy, so the default
`SameSite=Lax` cookie applies.

## Documentation Status

`docs/PRODUCT_SPEC.md` separates approved product requirements from proposed technical decisions
and unresolved questions. `docs/API_CONTRACT.md` and `docs/DATABASE_DESIGN.md` contain concrete
implementation proposals; details marked **PROPOSED** are not approved requirements.
`docs/PITCH_FEEDBACK.md` summarises the instructor's feedback on the pitch and the team's planned
follow-up.

## Team

| Member | Responsibilities |
|---|---|
| Yuliia Oliinyk | Frontend (psychologist dashboard, calendar, client booking flow), AI scheduling assistant, AWS deployment, user feedback report |
| Maxym Kyba | Backend, database, booking and reservation logic, authentication, payment processing |
| Melaniia Poliuha | Google Calendar integration, payment provider integration, user validation |

## Roadmap

Later MVP development milestones:

- AI scheduling assistant.

Google Calendar integration is implemented as one-way synchronisation: confirmed sessions are added
to a separate Sessionly calendar.

Other lower-priority work:

- appointment statistics;
- design improvements.
