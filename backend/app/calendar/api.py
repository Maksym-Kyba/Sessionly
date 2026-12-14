"""Public interface of the calendar module for other modules."""

import logging
from uuid import UUID

from app.calendar import service
from app.calendar.google_client import GoogleCalendarClient
from app.calendar.service import SessionFactory
from app.core.config import settings

logger = logging.getLogger(__name__)

__all__ = ["sync_booking_calendar"]


def sync_booking_calendar(
    booking_id: UUID,
    *,
    session_factory: SessionFactory | None = None,
    client: GoogleCalendarClient | None = None,
) -> None:
    """Add a newly confirmed booking to, or remove a cancelled one from, the Sessionly calendar.

    Intended to run after the booking transition has committed, for example as a background task.
    It never raises: a failure must not affect the booking or the payment, and any change that was
    not applied is retried on the psychologist's next synchronisation.
    """
    if not service.is_configured(settings):
        return
    try:
        if session_factory is None:
            from app.core.database import SessionLocal

            session_factory = SessionLocal
        service.sync_booking(
            session_factory, settings, client or service.default_client(settings), booking_id
        )
    except Exception:
        logger.warning("Google Calendar synchronisation failed; it will be retried later")
