"""Tests for the Google Calendar connection and one-way synchronisation of confirmed sessions.

Google is replaced by an in-memory fake; the HTTP client is tested separately against stubbed
responses. All database checks run on PostgreSQL.
"""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.accounts.dependencies import get_current_psychologist_id
from app.accounts.models import Psychologist
from app.availability.models import AvailabilitySlot
from app.booking import api as booking_api
from app.booking.schemas import PaymentResult
from app.calendar import api as calendar_api
from app.calendar import google_client
from app.calendar import router as calendar_router
from app.calendar import service
from app.calendar.google_client import (
    CALENDAR_SCOPE,
    CalendarEvent,
    GoogleAuthorizationRevoked,
    GoogleCalendarError,
    GoogleCalendarMissing,
    HttpGoogleCalendarClient,
)
from app.calendar.models import CalendarBookingEvent, CalendarConnection, ConnectionStatus
from app.core.config import settings
from app.core.database import get_db
from app.main import app

RETURN_URL = "http://localhost:3000/dashboard/profile"
RAW_REFRESH_TOKEN = "refresh-token-from-google"


class FakeGoogle:
    def __init__(self) -> None:
        self.exchanged: list[tuple[str, str]] = []
        self.calendars: list[tuple[str, str]] = []
        self.events: list[tuple[str, CalendarEvent]] = []
        self.revoked: list[str] = []
        self.deleted: list[tuple[str, str]] = []
        self.delete_errors: list[Exception] = []
        self.refresh_error: Exception | None = None
        self.insert_errors: list[Exception] = []

    def exchange_code(self, code: str, verifier: str) -> tuple[str, str]:
        self.exchanged.append((code, verifier))
        return RAW_REFRESH_TOKEN, "access-token"

    def refresh_access_token(self, refresh_token: str) -> str:
        assert refresh_token == RAW_REFRESH_TOKEN
        if self.refresh_error is not None:
            raise self.refresh_error
        return "access-token"

    def create_calendar(self, access_token: str, summary: str, time_zone: str) -> str:
        self.calendars.append((summary, time_zone))
        return f"calendar-{len(self.calendars)}@group.calendar.google.com"

    def insert_event(self, access_token: str, calendar_id: str, event: CalendarEvent) -> None:
        if self.insert_errors:
            raise self.insert_errors.pop(0)
        self.events.append((calendar_id, event))

    def delete_event(self, access_token: str, calendar_id: str, event_id: str) -> None:
        if self.delete_errors:
            raise self.delete_errors.pop(0)
        self.deleted.append((calendar_id, event_id))

    def revoke(self, token: str) -> None:
        self.revoked.append(token)


@pytest.fixture
def calendar_settings(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "client-id")
    monkeypatch.setattr(settings, "google_client_secret", "client-secret")
    monkeypatch.setattr(
        settings,
        "google_calendar_redirect_uri",
        "http://localhost:8000/api/v1/calendar/google/callback",
    )
    monkeypatch.setattr(
        settings, "calendar_token_encryption_key", SecretStr(Fernet.generate_key().decode())
    )
    monkeypatch.setattr(settings, "frontend_calendar_return_url", RETURN_URL)
    monkeypatch.setattr(
        settings,
        "frontend_auth_redirect_allowlist",
        [*settings.frontend_auth_redirect_allowlist, RETURN_URL],
    )
    return settings


@pytest.fixture
def fake_google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
def session_factory(database_engine):
    return sessionmaker(bind=database_engine, autoflush=False, autocommit=False)


@pytest.fixture
async def calendar_client(session_factory, psychologist, fake_google):
    """An HTTP client signed in as `psychologist`, with Google replaced by the fake."""

    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_psychologist_id] = lambda: psychologist.id
    app.dependency_overrides[calendar_router.callback_psychologist_id] = lambda: psychologist.id
    app.dependency_overrides[calendar_router.get_session_factory] = lambda: session_factory
    app.dependency_overrides[calendar_router.get_calendar_client] = lambda: fake_google
    app.dependency_overrides[calendar_router.get_optional_calendar_client] = lambda: fake_google
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def add_psychologist(database_engine, email: str) -> Psychologist:
    with Session(database_engine) as session, session.begin():
        other = Psychologist(display_name="Other", email=email, time_zone="Europe/Warsaw")
        session.add(other)
        session.flush()
        session.expunge(other)
    return other


def confirmed_booking(database_engine, psychologist_id: UUID, *, offset_minutes: int = 0) -> UUID:
    starts_at = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(
        days=2, minutes=offset_minutes
    )
    with Session(database_engine) as session, session.begin():
        slot = AvailabilitySlot(
            psychologist_id=psychologist_id,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(minutes=50),
            price_minor=120000,
            currency="UAH",
            state="published",
        )
        session.add(slot)
        session.flush()
        slot_id = slot.id
    with Session(database_engine) as session:
        hold = booking_api.create_hold(session, slot_id)
    with Session(database_engine) as session:
        outcome = booking_api.confirm_held_booking(
            session, hold.id, PaymentResult(payment_reference=f"ref-{uuid4().hex}", succeeded=True)
        )
        assert outcome == booking_api.ConfirmationOutcome.CONFIRMED
    return hold.id


def connect_directly(session_factory, psychologist_id: UUID, *, calendar_id="calendar-1") -> None:
    key = settings.calendar_token_encryption_key.get_secret_value()
    with session_factory() as session, session.begin():
        session.add(
            CalendarConnection(
                psychologist_id=psychologist_id,
                refresh_token_encrypted=service.encrypt(key, RAW_REFRESH_TOKEN),
                google_calendar_id=calendar_id,
                status=ConnectionStatus.ACTIVE,
            )
        )


def connection_for(session_factory, psychologist_id: UUID) -> CalendarConnection | None:
    with session_factory() as session:
        return session.scalar(
            select(CalendarConnection).where(CalendarConnection.psychologist_id == psychologist_id)
        )


def event_count(session_factory) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(CalendarBookingEvent))


async def start_connect(client: AsyncClient) -> tuple[str, str]:
    """Return (state, browser binding) from the connect redirect."""
    response = await client.get("/api/v1/calendar/google/connect")
    assert response.status_code == 302
    state = parse_qs(urlsplit(response.headers["location"]).query)["state"][0]
    binding = response.cookies.get(settings.calendar_oauth_cookie_name)
    assert binding
    return state, binding


def callback(client: AsyncClient, state: str, binding: str | None, **params: str):
    headers = {}
    # Only the explicit header may carry the binding, not cookies stored from earlier responses.
    client.cookies.clear()
    if binding is not None:
        headers["Cookie"] = f"{settings.calendar_oauth_cookie_name}={binding}"
    return client.get(
        "/api/v1/calendar/google/callback", params={"state": state, **params}, headers=headers
    )


def redirect_query(response) -> dict[str, list[str]]:
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith(RETURN_URL)
    return parse_qs(urlsplit(location).query)


# Connection flow


@pytest.mark.anyio
async def test_connect_is_unavailable_without_configuration(authenticated_client):
    response = await authenticated_client.get("/api/v1/calendar/google/connect")
    assert response.status_code == 503
    status = await authenticated_client.get("/api/v1/calendar/connection")
    assert status.status_code == 200
    assert status.json()["available"] is False


@pytest.mark.anyio
async def test_connect_requests_only_the_app_created_calendar_scope(
    calendar_settings, calendar_client
):
    response = await calendar_client.get("/api/v1/calendar/google/connect")
    assert response.status_code == 302
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["scope"] == [CALENDAR_SCOPE]
    assert query["access_type"] == ["offline"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"] == [settings.google_calendar_redirect_uri]


@pytest.mark.anyio
async def test_callback_stores_encrypted_connection_and_adds_upcoming_sessions(
    calendar_settings, calendar_client, fake_google, session_factory, database_engine, psychologist
):
    booking_id = confirmed_booking(database_engine, psychologist.id)
    state, binding = await start_connect(calendar_client)

    response = await callback(calendar_client, state, binding, code="auth-code")

    assert redirect_query(response) == {"calendar": ["connected"]}
    assert fake_google.calendars == [("Sessionly", "Europe/Kyiv")]
    connection = connection_for(session_factory, psychologist.id)
    assert connection is not None
    assert connection.status == ConnectionStatus.ACTIVE
    assert RAW_REFRESH_TOKEN not in connection.refresh_token_encrypted
    # The background synchronisation added the already confirmed session.
    assert len(fake_google.events) == 1
    calendar_id, event = fake_google.events[0]
    assert calendar_id == connection.google_calendar_id
    assert event.event_id == booking_id.hex
    assert event.time_zone == "Europe/Kyiv"
    assert "@" not in event.summary + event.description


@pytest.mark.anyio
async def test_callback_rejects_a_missing_browser_binding(
    calendar_settings, calendar_client, fake_google, session_factory, psychologist
):
    state, _ = await start_connect(calendar_client)
    response = await callback(calendar_client, state, None, code="auth-code")
    assert redirect_query(response) == {"calendar_error": ["failed"]}
    assert fake_google.exchanged == []
    assert connection_for(session_factory, psychologist.id) is None


@pytest.mark.anyio
async def test_cancelled_consent_consumes_the_state(
    calendar_settings, calendar_client, fake_google, session_factory, psychologist
):
    state, binding = await start_connect(calendar_client)
    cancelled = await callback(calendar_client, state, binding, error="access_denied")
    assert redirect_query(cancelled) == {"calendar_error": ["cancelled"]}

    replay = await callback(calendar_client, state, binding, code="auth-code")
    assert redirect_query(replay) == {"calendar_error": ["failed"]}
    assert fake_google.exchanged == []
    assert connection_for(session_factory, psychologist.id) is None


@pytest.mark.anyio
async def test_state_of_another_psychologist_cannot_complete_the_connection(
    calendar_settings, calendar_client, fake_google, session_factory, database_engine, psychologist
):
    state, binding = await start_connect(calendar_client)
    other = add_psychologist(database_engine, "other@example.test")
    app.dependency_overrides[calendar_router.callback_psychologist_id] = lambda: other.id

    response = await callback(calendar_client, state, binding, code="auth-code")

    assert redirect_query(response) == {"calendar_error": ["failed"]}
    assert connection_for(session_factory, other.id) is None
    assert connection_for(session_factory, psychologist.id) is None


@pytest.mark.anyio
async def test_callback_without_a_session_redirects_with_an_error(
    calendar_settings, calendar_client
):
    del app.dependency_overrides[calendar_router.callback_psychologist_id]
    response = await calendar_client.get(
        "/api/v1/calendar/google/callback", params={"state": "x", "code": "y"}
    )
    assert redirect_query(response) == {"calendar_error": ["session"]}


@pytest.mark.anyio
async def test_reconnecting_adds_sessions_to_the_new_calendar(
    calendar_settings, calendar_client, fake_google, database_engine, psychologist
):
    confirmed_booking(database_engine, psychologist.id)
    for _ in range(2):
        state, binding = await start_connect(calendar_client)
        await callback(calendar_client, state, binding, code="auth-code")

    assert [calendar_id for calendar_id, _ in fake_google.events] == [
        "calendar-1@group.calendar.google.com",
        "calendar-2@group.calendar.google.com",
    ]


# Synchronisation


def test_synchronisation_is_idempotent_and_skips_unconfirmed_bookings(
    calendar_settings, fake_google, session_factory, database_engine, psychologist
):
    booking_id = confirmed_booking(database_engine, psychologist.id)
    with Session(database_engine) as session, session.begin():
        starts_at = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(days=4)
        slot = AvailabilitySlot(
            psychologist_id=psychologist.id,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(minutes=50),
            price_minor=120000,
            currency="UAH",
            state="published",
        )
        session.add(slot)
        session.flush()
        held_slot_id = slot.id
    with Session(database_engine) as session:
        booking_api.create_hold(session, held_slot_id)
    connect_directly(session_factory, psychologist.id)

    first = service.sync_psychologist(session_factory, settings, fake_google, psychologist.id)
    second = service.sync_psychologist(session_factory, settings, fake_google, psychologist.id)

    assert (first, second) == (1, 0)
    assert [event.event_id for _, event in fake_google.events] == [booking_id.hex]
    assert event_count(session_factory) == 1


def test_temporary_google_failure_is_retried(
    calendar_settings, fake_google, session_factory, database_engine, psychologist
):
    confirmed_booking(database_engine, psychologist.id)
    connect_directly(session_factory, psychologist.id)
    fake_google.insert_errors = [GoogleCalendarError("unavailable")]

    assert service.sync_psychologist(session_factory, settings, fake_google, psychologist.id) == 0
    assert event_count(session_factory) == 0
    assert connection_for(session_factory, psychologist.id).status == ConnectionStatus.ACTIVE

    assert service.sync_psychologist(session_factory, settings, fake_google, psychologist.id) == 1
    assert event_count(session_factory) == 1


@pytest.mark.parametrize(
    "failure",
    ["refresh", GoogleAuthorizationRevoked("revoked"), GoogleCalendarMissing("deleted")],
)
def test_lost_access_marks_the_connection_for_reconnection(
    failure, calendar_settings, fake_google, session_factory, database_engine, psychologist
):
    confirmed_booking(database_engine, psychologist.id)
    connect_directly(session_factory, psychologist.id)
    if failure == "refresh":
        fake_google.refresh_error = GoogleAuthorizationRevoked("revoked")
    else:
        fake_google.insert_errors = [failure]

    assert service.sync_psychologist(session_factory, settings, fake_google, psychologist.id) == 0
    assert (
        connection_for(session_factory, psychologist.id).status
        == ConnectionStatus.NEEDS_RECONNECT
    )
    # No further Google calls until the psychologist reconnects.
    fake_google.refresh_error = None
    assert service.sync_psychologist(session_factory, settings, fake_google, psychologist.id) == 0
    assert fake_google.events == []


def test_synchronisation_never_crosses_psychologists(
    calendar_settings, fake_google, session_factory, database_engine, psychologist
):
    confirmed_booking(database_engine, psychologist.id)
    other = add_psychologist(database_engine, "other@example.test")
    other_booking = confirmed_booking(database_engine, other.id, offset_minutes=60)
    connect_directly(session_factory, other.id, calendar_id="other-calendar")

    assert service.sync_psychologist(session_factory, settings, fake_google, psychologist.id) == 0
    assert service.sync_psychologist(session_factory, settings, fake_google, other.id) == 1
    assert [(cid, event.event_id) for cid, event in fake_google.events] == [
        ("other-calendar", other_booking.hex)
    ]
    assert fake_google.events[0][1].time_zone == "Europe/Warsaw"


@pytest.mark.anyio
async def test_connection_status_is_per_psychologist(
    calendar_settings, calendar_client, session_factory, database_engine
):
    other = add_psychologist(database_engine, "other@example.test")
    connect_directly(session_factory, other.id)

    response = await calendar_client.get("/api/v1/calendar/connection")

    assert response.status_code == 200
    assert response.json() == {
        "available": True,
        "status": "NOT_CONNECTED",
        "calendar_name": "Sessionly",
        "connected_at": None,
    }


@pytest.mark.anyio
async def test_connection_status_retries_pending_sessions(
    calendar_settings, calendar_client, fake_google, session_factory, database_engine, psychologist
):
    confirmed_booking(database_engine, psychologist.id)
    connect_directly(session_factory, psychologist.id)

    response = await calendar_client.get("/api/v1/calendar/connection")

    assert response.json()["status"] == "ACTIVE"
    assert len(fake_google.events) == 1


@pytest.mark.anyio
async def test_disconnect_removes_the_connection_and_revokes_access(
    calendar_settings, calendar_client, fake_google, session_factory, database_engine, psychologist
):
    confirmed_booking(database_engine, psychologist.id)
    connect_directly(session_factory, psychologist.id)
    service.sync_psychologist(session_factory, settings, fake_google, psychologist.id)

    response = await calendar_client.delete("/api/v1/calendar/connection")

    assert response.status_code == 204
    assert fake_google.revoked == [RAW_REFRESH_TOKEN]
    assert connection_for(session_factory, psychologist.id) is None
    assert event_count(session_factory) == 0
    again = await calendar_client.delete("/api/v1/calendar/connection")
    assert again.status_code == 404


def test_cancelled_session_is_removed_from_google_and_retried_after_failure(
    calendar_settings, fake_google, session_factory, database_engine, psychologist
):
    kept = confirmed_booking(database_engine, psychologist.id)
    cancelled = confirmed_booking(database_engine, psychologist.id, offset_minutes=60)
    connect_directly(session_factory, psychologist.id)
    assert service.sync_psychologist(session_factory, settings, fake_google, psychologist.id) == 2

    with Session(database_engine) as session:
        outcome, _ = booking_api.cancel_booking_by_psychologist(
            session, cancelled, psychologist.id
        )
    assert outcome == booking_api.CancellationOutcome.CANCELLED
    fake_google.delete_errors = [GoogleCalendarError("unavailable")]

    service.sync_psychologist(session_factory, settings, fake_google, psychologist.id)
    assert fake_google.deleted == []
    assert event_count(session_factory) == 2

    service.sync_psychologist(session_factory, settings, fake_google, psychologist.id)
    assert fake_google.deleted == [("calendar-1", cancelled.hex)]
    with session_factory() as session:
        remaining = set(session.scalars(select(CalendarBookingEvent.booking_id)))
    assert remaining == {kept}
    # The cancelled booking is never added again.
    service.sync_psychologist(session_factory, settings, fake_google, psychologist.id)
    assert [event.event_id for _, event in fake_google.events] == [kept.hex, cancelled.hex]


def test_sync_booking_calendar_removes_a_cancelled_event(
    calendar_settings, fake_google, session_factory, database_engine, psychologist
):
    booking_id = confirmed_booking(database_engine, psychologist.id)
    connect_directly(session_factory, psychologist.id)
    calendar_api.sync_booking_calendar(
        booking_id, session_factory=session_factory, client=fake_google
    )
    with Session(database_engine) as session:
        booking_api.cancel_booking_by_psychologist(session, booking_id, psychologist.id)

    calendar_api.sync_booking_calendar(
        booking_id, session_factory=session_factory, client=fake_google
    )

    assert fake_google.deleted == [("calendar-1", booking_id.hex)]
    assert event_count(session_factory) == 0


# Integration with payments


@pytest.mark.anyio
async def test_confirmed_mock_payment_schedules_calendar_synchronisation(
    monkeypatch, api_client, email_sender, database_engine, psychologist
):
    from test_payments_mock_api import create_client_booking, headers_for

    scheduled: list[UUID] = []
    monkeypatch.setattr(calendar_api, "sync_booking_calendar", scheduled.append)
    booking_id, token = await create_client_booking(
        api_client, email_sender, database_engine, psychologist
    )

    failed = await api_client.post(
        f"/api/v1/bookings/{booking_id}/payments/mock",
        json={"result": "failure"},
        headers=headers_for(token, uuid4().hex),
    )
    assert failed.status_code == 201
    assert scheduled == []

    paid = await api_client.post(
        f"/api/v1/bookings/{booking_id}/payments/mock",
        json={"result": "success"},
        headers=headers_for(token, uuid4().hex),
    )
    assert paid.status_code == 201
    assert scheduled == [UUID(booking_id)]


def test_background_synchronisation_never_raises(calendar_settings, session_factory):
    class BrokenGoogle(FakeGoogle):
        def refresh_access_token(self, refresh_token: str) -> str:
            raise RuntimeError("unexpected")

    calendar_api.sync_booking_calendar(
        uuid4(), session_factory=session_factory, client=BrokenGoogle()
    )


# HTTP client


class _Response:
    def __init__(self, status_code: int, body: dict | None = None) -> None:
        self.status_code = status_code
        self._body = body or {}

    def json(self) -> dict:
        return self._body


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [
        (200, None),
        (409, None),
        (401, GoogleAuthorizationRevoked),
        (404, GoogleCalendarMissing),
        (403, GoogleCalendarError),
        (500, GoogleCalendarError),
    ],
)
def test_http_client_maps_event_insert_responses(monkeypatch, status_code, expected):
    monkeypatch.setattr(google_client.httpx, "post", lambda *a, **k: _Response(status_code))
    client = HttpGoogleCalendarClient("id", "secret", "http://localhost/callback")
    event = CalendarEvent("abcde12345", "s", "d", "2026-01-01T10:00:00+00:00", "x", "UTC")
    if expected is None:
        client.insert_event("token", "calendar", event)
    else:
        with pytest.raises(expected):
            client.insert_event("token", "calendar", event)


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [
        (204, None),
        (404, None),
        (410, None),
        (401, GoogleAuthorizationRevoked),
        (500, GoogleCalendarError),
    ],
)
def test_http_client_maps_event_delete_responses(monkeypatch, status_code, expected):
    monkeypatch.setattr(google_client.httpx, "delete", lambda *a, **k: _Response(status_code))
    client = HttpGoogleCalendarClient("id", "secret", "http://localhost/callback")
    if expected is None:
        client.delete_event("token", "calendar", "abcde12345")
    else:
        with pytest.raises(expected):
            client.delete_event("token", "calendar", "abcde12345")


def test_http_client_requires_the_calendar_scope_to_be_granted(monkeypatch):
    monkeypatch.setattr(
        google_client.httpx,
        "post",
        lambda *a, **k: _Response(
            200, {"refresh_token": "r", "access_token": "a", "scope": "openid"}
        ),
    )
    client = HttpGoogleCalendarClient("id", "secret", "http://localhost/callback")
    with pytest.raises(GoogleAuthorizationRevoked):
        client.exchange_code("code", "verifier")


def test_http_client_network_errors_are_temporary(monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(google_client.httpx, "post", fail)
    client = HttpGoogleCalendarClient("id", "secret", "http://localhost/callback")
    with pytest.raises(GoogleCalendarError) as raised:
        client.refresh_access_token("token")
    assert not isinstance(raised.value, GoogleAuthorizationRevoked)
