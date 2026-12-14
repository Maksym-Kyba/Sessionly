"""Internal public interface for booking reservations and payment integration."""

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.booking import service
from app.booking.schemas import (
    BookingConflict,
    BookingHold,
    BookingTerms,
    BookingTermsChanged,
    CalendarBooking,
    CancellationOutcome,
    ConfirmationOutcome,
    PayableBooking,
    PaymentResult,
    PublicBookingCreation,
    PsychologistBookingPage,
)
from app.notifications.api import InvalidVerificationToken

__all__ = [
    "BookingConflict",
    "BookingTerms",
    "BookingTermsChanged",
    "BookingHold",
    "CalendarBooking",
    "CancellationOutcome",
    "ConfirmationOutcome",
    "IdempotencyConflict",
    "InvalidVerificationToken",
    "PayableBooking",
    "PaymentResult",
    "PublicBookingCreation",
    "available_slot_ids",
    "booking_psychologist_id",
    "cancel_booking_by_psychologist",
    "cancelled_booking_ids",
    "confirm_held_booking",
    "create_hold",
    "get_payable_booking",
    "get_client_booking",
    "get_psychologist_booking",
    "list_psychologist_bookings",
    "recover_client_access_token",
    "upcoming_confirmed_bookings_for_calendar",
    "create_verified_hold",
]

IdempotencyConflict = service.IdempotencyConflict


def create_hold(
    session: Session, slot_id: UUID, expected_terms: BookingTerms | None = None
) -> BookingHold:
    """Create a reservation internally; Phase B must verify client email before calling."""
    return service.create_hold(session, slot_id, expected_terms)


def create_verified_hold(
    session: Session,
    slot_id: UUID,
    booking_verification_token: str,
    idempotency_key: str,
    client_name: str | None = None,
    expected_terms: BookingTerms | None = None,
) -> PublicBookingCreation:
    return service.create_verified_hold(
        session,
        slot_id,
        booking_verification_token,
        idempotency_key,
        client_name,
        expected_terms,
    )


def recover_client_access_token(
    session: Session, booking_id: UUID, booking_verification_token: str
):
    return service.recover_client_access_token(session, booking_id, booking_verification_token)


def get_client_booking(session: Session, booking_id: UUID, access_token: str):
    return service.get_client_booking(session, booking_id, access_token)


def get_psychologist_booking(session: Session, booking_id: UUID, psychologist_id: UUID):
    return service.get_psychologist_booking(session, booking_id, psychologist_id)


def list_psychologist_bookings(
    session: Session,
    psychologist_id: UUID,
    *,
    limit: int,
    offset: int,
    from_: datetime | None = None,
) -> PsychologistBookingPage:
    return service.list_psychologist_bookings(
        session, psychologist_id, limit=limit, offset=offset, from_=from_
    )


def available_slot_ids(
    session: Session, psychologist_id: UUID, slots: list[tuple[UUID, datetime, datetime]]
) -> set[UUID]:
    return service.available_slot_ids(session, psychologist_id, slots)


def get_payable_booking(session: Session, booking_id: UUID) -> PayableBooking | None:
    return service.get_payable_booking(session, booking_id)


def confirm_held_booking(
    session: Session, booking_id: UUID, payment_result: PaymentResult
) -> ConfirmationOutcome:
    return service.confirm_held_booking(session, booking_id, payment_result)


def booking_psychologist_id(session: Session, booking_id: UUID) -> UUID | None:
    """Return the psychologist who owns a booking, in any status."""
    return service.booking_psychologist_id(session, booking_id)


def cancelled_booking_ids(
    session: Session, psychologist_id: UUID, booking_ids: list[UUID]
) -> set[UUID]:
    """Return which of the psychologist's given bookings are cancelled."""
    return service.cancelled_booking_ids(session, psychologist_id, booking_ids)


def cancel_booking_by_psychologist(session: Session, booking_id: UUID, psychologist_id: UUID):
    return service.cancel_booking_by_psychologist(session, booking_id, psychologist_id)


def upcoming_confirmed_bookings_for_calendar(
    session: Session, psychologist_id: UUID, *, limit: int
) -> list[CalendarBooking]:
    """Return the psychologist's confirmed bookings that have not ended yet, earliest first."""
    return service.upcoming_confirmed_bookings_for_calendar(
        session, psychologist_id, limit=limit
    )
