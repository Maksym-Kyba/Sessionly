from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.calendar.models import CalendarBookingEvent, CalendarConnection, CalendarOAuthTransaction


def delete_expired_transactions(session: Session, now: datetime) -> None:
    session.execute(
        delete(CalendarOAuthTransaction).where(CalendarOAuthTransaction.expires_at <= now)
    )


def add_transaction(session: Session, transaction: CalendarOAuthTransaction) -> None:
    session.add(transaction)
    session.flush()


def get_transaction_for_update(session: Session, state_hash: str) -> CalendarOAuthTransaction | None:
    return session.scalar(
        select(CalendarOAuthTransaction)
        .where(CalendarOAuthTransaction.state_hash == state_hash)
        .with_for_update()
    )


def get_connection(
    session: Session, psychologist_id: UUID, *, lock: bool = False
) -> CalendarConnection | None:
    statement = select(CalendarConnection).where(
        CalendarConnection.psychologist_id == psychologist_id
    )
    if lock:
        statement = statement.with_for_update()
    return session.scalar(statement)


def add_connection(session: Session, connection: CalendarConnection) -> None:
    session.add(connection)
    session.flush()


def delete_connection(session: Session, connection: CalendarConnection) -> None:
    session.delete(connection)
    session.flush()


def delete_booking_events(session: Session, psychologist_id: UUID) -> None:
    session.execute(
        delete(CalendarBookingEvent).where(CalendarBookingEvent.psychologist_id == psychologist_id)
    )


def synced_booking_ids(
    session: Session, psychologist_id: UUID, booking_ids: list[UUID]
) -> set[UUID]:
    if not booking_ids:
        return set()
    return set(
        session.scalars(
            select(CalendarBookingEvent.booking_id).where(
                CalendarBookingEvent.psychologist_id == psychologist_id,
                CalendarBookingEvent.booking_id.in_(booking_ids),
            )
        )
    )


def booking_events(session: Session, psychologist_id: UUID) -> list[CalendarBookingEvent]:
    return list(
        session.scalars(
            select(CalendarBookingEvent).where(
                CalendarBookingEvent.psychologist_id == psychologist_id
            )
        )
    )


def delete_booking_event(session: Session, booking_id: UUID) -> None:
    session.execute(delete(CalendarBookingEvent).where(CalendarBookingEvent.booking_id == booking_id))


def record_booking_event(
    session: Session,
    *,
    booking_id: UUID,
    psychologist_id: UUID,
    google_calendar_id: str,
    google_event_id: str,
) -> None:
    session.execute(
        insert(CalendarBookingEvent)
        .values(
            booking_id=booking_id,
            psychologist_id=psychologist_id,
            google_calendar_id=google_calendar_id,
            google_event_id=google_event_id,
        )
        .on_conflict_do_nothing(index_elements=[CalendarBookingEvent.booking_id])
    )
