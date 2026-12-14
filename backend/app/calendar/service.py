"""Google Calendar connection and one-way synchronisation of confirmed sessions.

Sessionly only writes to a secondary calendar that it creates itself during connection. It never
reads the psychologist's other calendars, so Google busy times do not affect availability.

Synchronisation is idempotent: every Google event ID is derived from the booking ID, and a booking
is recorded in `calendar_booking_events` once Google has accepted its event. Bookings that could
not be added are retried on the next synchronisation for the same psychologist.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.accounts import api as accounts_api
from app.booking import api as booking_api
from app.calendar import repository
from app.calendar.google_client import (
    CalendarEvent,
    GoogleAuthorizationRevoked,
    GoogleCalendarClient,
    GoogleCalendarError,
    GoogleCalendarMissing,
    HttpGoogleCalendarClient,
    authorization_url,
)
from app.calendar.models import (
    CalendarConnection,
    CalendarOAuthTransaction,
    ConnectionStatus,
)
from app.calendar.security import create_pkce_pair, decrypt, encrypt, random_token, sha256_hex
from app.core.config import Settings

logger = logging.getLogger(__name__)

OAUTH_TRANSACTION_TTL = timedelta(minutes=10)
SYNC_BATCH_LIMIT = 100
CALENDAR_SUMMARY = "Sessionly"
EVENT_SUMMARY = "Консультація · Sessionly"
EVENT_DESCRIPTION = (
    "Підтверджена сесія, заброньована через Sessionly. Деталі бронювання — у кабінеті Sessionly."
)

SessionFactory = Callable[[], Session]


class CalendarNotConfigured(Exception):
    pass


class CalendarConnectFailed(Exception):
    pass


@dataclass(frozen=True)
class CalendarConfig:
    client_id: str
    client_secret: str
    redirect_uri: str
    encryption_key: str
    return_url: str


@dataclass(frozen=True)
class ConnectionInfo:
    available: bool
    status: str
    connected_at: datetime | None


def calendar_config(settings: Settings) -> CalendarConfig:
    key = settings.calendar_token_encryption_key
    if (
        not settings.google_client_id
        or not settings.google_client_secret
        or not settings.google_calendar_redirect_uri
        or key is None
        or not key.get_secret_value()
        or not settings.frontend_calendar_return_url
    ):
        raise CalendarNotConfigured
    return CalendarConfig(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_calendar_redirect_uri,
        encryption_key=key.get_secret_value(),
        return_url=settings.frontend_calendar_return_url,
    )


def is_configured(settings: Settings) -> bool:
    try:
        calendar_config(settings)
    except CalendarNotConfigured:
        return False
    return True


def default_client(settings: Settings) -> GoogleCalendarClient:
    config = calendar_config(settings)
    return HttpGoogleCalendarClient(config.client_id, config.client_secret, config.redirect_uri)


# Connection


def begin_connect(session: Session, settings: Settings, psychologist_id: UUID) -> tuple[str, str]:
    """Create a consent transaction and return (Google authorisation URL, browser binding)."""
    config = calendar_config(settings)
    state = random_token()
    browser_binding = random_token()
    verifier, challenge = create_pkce_pair()
    now = datetime.now(UTC)
    repository.delete_expired_transactions(session, now)
    repository.add_transaction(
        session,
        CalendarOAuthTransaction(
            psychologist_id=psychologist_id,
            state_hash=sha256_hex(state),
            browser_binding_hash=sha256_hex(browser_binding),
            pkce_verifier_encrypted=encrypt(config.encryption_key, verifier),
            expires_at=now + OAUTH_TRANSACTION_TTL,
        ),
    )
    session.commit()
    return (
        authorization_url(config.client_id, config.redirect_uri, state, challenge),
        browser_binding,
    )


def _consume_transaction(
    session: Session,
    config: CalendarConfig,
    psychologist_id: UUID,
    state: str,
    browser_binding: str | None,
) -> str:
    """Mark the transaction consumed and return its PKCE verifier; reject any mismatch."""
    transaction = repository.get_transaction_for_update(session, sha256_hex(state))
    now = datetime.now(UTC)
    if (
        transaction is None
        or transaction.consumed_at is not None
        or transaction.expires_at <= now
        or transaction.psychologist_id != psychologist_id
        or not browser_binding
        or not compare_digest(transaction.browser_binding_hash, sha256_hex(browser_binding))
    ):
        session.rollback()
        raise CalendarConnectFailed
    try:
        verifier = decrypt(config.encryption_key, transaction.pkce_verifier_encrypted)
    except ValueError as exc:
        session.rollback()
        raise CalendarConnectFailed from exc
    transaction.consumed_at = now
    session.commit()
    return verifier


def complete_connect(
    session: Session,
    settings: Settings,
    client: GoogleCalendarClient,
    psychologist_id: UUID,
    state: str,
    browser_binding: str | None,
    code: str | None,
) -> None:
    """Exchange the consent code, create the Sessionly calendar and store the connection.

    The transaction is consumed before the code is checked, so that a cancelled or replayed
    consent can never be completed later with the same state.
    """
    config = calendar_config(settings)
    verifier = _consume_transaction(session, config, psychologist_id, state, browser_binding)
    if not code:
        raise CalendarConnectFailed
    psychologist = accounts_api.psychologist_by_id(session, psychologist_id)
    if psychologist is None:
        session.rollback()
        raise CalendarConnectFailed
    time_zone = psychologist.time_zone
    session.rollback()
    try:
        refresh_token, access_token = client.exchange_code(code, verifier)
        calendar_id = client.create_calendar(access_token, CALENDAR_SUMMARY, time_zone)
    except GoogleCalendarError as exc:
        raise CalendarConnectFailed from exc

    encrypted_token = encrypt(config.encryption_key, refresh_token)
    with session.begin():
        connection = repository.get_connection(session, psychologist_id, lock=True)
        # Events recorded for an earlier calendar are forgotten, so that the new calendar also
        # receives every upcoming confirmed session.
        repository.delete_booking_events(session, psychologist_id)
        if connection is None:
            repository.add_connection(
                session,
                CalendarConnection(
                    psychologist_id=psychologist_id,
                    refresh_token_encrypted=encrypted_token,
                    google_calendar_id=calendar_id,
                    status=ConnectionStatus.ACTIVE,
                ),
            )
        else:
            connection.refresh_token_encrypted = encrypted_token
            connection.google_calendar_id = calendar_id
            connection.status = ConnectionStatus.ACTIVE
            connection.connected_at = datetime.now(UTC)


def connection_info(session: Session, settings: Settings, psychologist_id: UUID) -> ConnectionInfo:
    if not is_configured(settings):
        return ConnectionInfo(available=False, status="NOT_CONNECTED", connected_at=None)
    connection = repository.get_connection(session, psychologist_id)
    session.rollback()
    if connection is None:
        return ConnectionInfo(available=True, status="NOT_CONNECTED", connected_at=None)
    return ConnectionInfo(
        available=True, status=connection.status, connected_at=connection.connected_at
    )


def disconnect(
    session: Session, settings: Settings, client: GoogleCalendarClient, psychologist_id: UUID
) -> bool:
    """Remove the connection and revoke Google access. Events already in Google stay there."""
    config = calendar_config(settings)
    with session.begin():
        connection = repository.get_connection(session, psychologist_id, lock=True)
        if connection is None:
            return False
        encrypted_token = connection.refresh_token_encrypted
        repository.delete_booking_events(session, psychologist_id)
        repository.delete_connection(session, connection)
    try:
        client.revoke(decrypt(config.encryption_key, encrypted_token))
    except (ValueError, GoogleCalendarError):
        pass
    return True


# Synchronisation


def _event_for(booking: booking_api.CalendarBooking, time_zone: str) -> CalendarEvent:
    return CalendarEvent(
        # Google accepts lowercase hex as event IDs, so the booking ID makes inserts idempotent.
        event_id=booking.id.hex,
        summary=EVENT_SUMMARY,
        description=EVENT_DESCRIPTION,
        starts_at_iso=booking.starts_at.astimezone(UTC).isoformat(),
        ends_at_iso=booking.ends_at.astimezone(UTC).isoformat(),
        time_zone=time_zone,
    )


def _mark_needs_reconnect(session_factory: SessionFactory, connection_id: UUID) -> None:
    with session_factory() as session, session.begin():
        session.execute(
            update(CalendarConnection)
            .where(
                CalendarConnection.id == connection_id,
                CalendarConnection.status == ConnectionStatus.ACTIVE,
            )
            .values(status=ConnectionStatus.NEEDS_RECONNECT)
        )


def sync_psychologist(
    session_factory: SessionFactory,
    settings: Settings,
    client: GoogleCalendarClient,
    psychologist_id: UUID,
) -> int:
    """Bring the Sessionly calendar in line with the psychologist's bookings.

    Adds upcoming confirmed sessions that are not in Google yet, then removes the events of
    cancelled sessions, and returns how many events were added. Removal runs last, so a booking
    cancelled while its event was being added is still cleaned up. No database transaction is held
    while Google is called.
    """
    config = calendar_config(settings)
    with session_factory() as session:
        connection = repository.get_connection(session, psychologist_id)
        if connection is None or connection.status != ConnectionStatus.ACTIVE:
            return 0
        connection_id = connection.id
        calendar_id = connection.google_calendar_id
        encrypted_token = connection.refresh_token_encrypted
        bookings = booking_api.upcoming_confirmed_bookings_for_calendar(
            session, psychologist_id, limit=SYNC_BATCH_LIMIT
        )
        synced = repository.synced_booking_ids(
            session, psychologist_id, [booking.id for booking in bookings]
        )
        pending = [booking for booking in bookings if booking.id not in synced]
        psychologist = accounts_api.psychologist_by_id(session, psychologist_id)
        time_zone = psychologist.time_zone if psychologist is not None else "UTC"
        session.rollback()

    access_token: str | None = None

    def token() -> str:
        nonlocal access_token
        if access_token is None:
            access_token = client.refresh_access_token(
                decrypt(config.encryption_key, encrypted_token)
            )
        return access_token

    added = 0
    try:
        for booking in pending:
            event = _event_for(booking, time_zone)
            client.insert_event(token(), calendar_id, event)
            with session_factory() as session, session.begin():
                repository.record_booking_event(
                    session,
                    booking_id=booking.id,
                    psychologist_id=psychologist_id,
                    google_calendar_id=calendar_id,
                    google_event_id=event.event_id,
                )
            added += 1
        _remove_cancelled_events(session_factory, client, psychologist_id, token)
    except (GoogleAuthorizationRevoked, GoogleCalendarMissing, ValueError):
        _mark_needs_reconnect(session_factory, connection_id)
    except GoogleCalendarError:
        # Temporary failure: the remaining changes are retried on the next synchronisation.
        logger.warning("Google Calendar synchronisation failed; it will be retried later")
    return added


def _remove_cancelled_events(
    session_factory: SessionFactory,
    client: GoogleCalendarClient,
    psychologist_id: UUID,
    token: Callable[[], str],
) -> None:
    with session_factory() as session:
        events = {
            event.booking_id: (event.google_calendar_id, event.google_event_id)
            for event in repository.booking_events(session, psychologist_id)
        }
        cancelled = booking_api.cancelled_booking_ids(session, psychologist_id, list(events))
        session.rollback()
    for booking_id in sorted(cancelled):
        calendar_id, event_id = events[booking_id]
        client.delete_event(token(), calendar_id, event_id)
        with session_factory() as session, session.begin():
            repository.delete_booking_event(session, booking_id)


def sync_booking(
    session_factory: SessionFactory,
    settings: Settings,
    client: GoogleCalendarClient,
    booking_id: UUID,
) -> int:
    """Synchronise the psychologist who owns a booking that was just confirmed or cancelled."""
    with session_factory() as session:
        psychologist_id = booking_api.booking_psychologist_id(session, booking_id)
        session.rollback()
    if psychologist_id is None:
        return 0
    return sync_psychologist(session_factory, settings, client, psychologist_id)
