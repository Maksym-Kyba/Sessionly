"""Tests for psychologist cancellation of confirmed bookings."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.accounts.models import Psychologist
from app.availability.models import AvailabilitySlot
from app.booking import api as booking_api
from app.booking.models import Booking, BookingStatus
from app.booking.schemas import PaymentResult
from app.calendar import api as calendar_api


def add_slot(database_engine, psychologist_id: UUID, *, days: int = 2) -> UUID:
    starts_at = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(days=days)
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
        return slot.id


def held_booking(database_engine, slot_id: UUID) -> UUID:
    with Session(database_engine) as session:
        return booking_api.create_hold(session, slot_id).id


def confirm(database_engine, booking_id: UUID) -> None:
    with Session(database_engine) as session:
        outcome = booking_api.confirm_held_booking(
            session, booking_id, PaymentResult(payment_reference=f"ref-{uuid4().hex}", succeeded=True)
        )
    assert outcome == booking_api.ConfirmationOutcome.CONFIRMED


def confirmed_booking(database_engine, psychologist_id: UUID) -> tuple[UUID, UUID]:
    slot_id = add_slot(database_engine, psychologist_id)
    booking_id = held_booking(database_engine, slot_id)
    confirm(database_engine, booking_id)
    return booking_id, slot_id


def stored(database_engine, booking_id: UUID) -> Booking:
    with Session(database_engine) as session:
        booking = session.get(Booking, booking_id)
        session.expunge(booking)
        return booking


def cancel_path(booking_id) -> str:
    return f"/api/v1/accounts/me/bookings/{booking_id}/cancel"


@pytest.fixture
def scheduled_syncs(monkeypatch) -> list[UUID]:
    scheduled: list[UUID] = []
    monkeypatch.setattr(calendar_api, "sync_booking_calendar", scheduled.append)
    return scheduled


@pytest.mark.anyio
async def test_cancelling_frees_the_time_and_schedules_calendar_sync(
    authenticated_client, database_engine, psychologist, scheduled_syncs
):
    booking_id, slot_id = confirmed_booking(database_engine, psychologist.id)

    response = await authenticated_client.post(cancel_path(booking_id))

    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"
    booking = stored(database_engine, booking_id)
    assert booking.status == BookingStatus.CANCELLED
    assert booking.cancelled_at is not None
    assert booking.confirmed_at is not None
    assert scheduled_syncs == [booking_id]
    # The same interval can be booked again.
    new_booking = held_booking(database_engine, slot_id)
    assert stored(database_engine, new_booking).status == BookingStatus.HELD


@pytest.mark.anyio
async def test_repeated_cancellation_is_idempotent(
    authenticated_client, database_engine, psychologist, scheduled_syncs
):
    booking_id, _ = confirmed_booking(database_engine, psychologist.id)
    first = await authenticated_client.post(cancel_path(booking_id))
    second = await authenticated_client.post(cancel_path(booking_id))

    assert (first.status_code, second.status_code) == (200, 200)
    assert second.json()["status"] == "CANCELLED"


@pytest.mark.anyio
async def test_booking_of_another_psychologist_is_not_found(
    authenticated_client, database_engine, scheduled_syncs
):
    with Session(database_engine) as session, session.begin():
        other = Psychologist(display_name="Other", email="other@example.test", time_zone="UTC")
        session.add(other)
        session.flush()
        other_id = other.id
    booking_id, _ = confirmed_booking(database_engine, other_id)

    response = await authenticated_client.post(cancel_path(booking_id))
    unknown = await authenticated_client.post(cancel_path(uuid4()))

    assert (response.status_code, unknown.status_code) == (404, 404)
    assert stored(database_engine, booking_id).status == BookingStatus.CONFIRMED
    assert scheduled_syncs == []


@pytest.mark.anyio
async def test_held_booking_cannot_be_cancelled(
    authenticated_client, database_engine, psychologist, scheduled_syncs
):
    booking_id = held_booking(database_engine, add_slot(database_engine, psychologist.id))

    response = await authenticated_client.post(cancel_path(booking_id))

    assert response.status_code == 409
    assert stored(database_engine, booking_id).status == BookingStatus.HELD


@pytest.mark.anyio
async def test_started_session_cannot_be_cancelled(
    authenticated_client, database_engine, psychologist, scheduled_syncs
):
    booking_id, _ = confirmed_booking(database_engine, psychologist.id)
    with Session(database_engine) as session, session.begin():
        now = datetime.now(UTC)
        session.execute(
            update(Booking)
            .where(Booking.id == booking_id)
            .values(starts_at=now - timedelta(minutes=5), ends_at=now + timedelta(minutes=45))
        )

    response = await authenticated_client.post(cancel_path(booking_id))

    assert response.status_code == 409
    assert stored(database_engine, booking_id).status == BookingStatus.CONFIRMED


def test_cancelled_booking_cannot_be_confirmed_by_a_later_payment(database_engine, psychologist):
    booking_id, _ = confirmed_booking(database_engine, psychologist.id)
    with Session(database_engine) as session:
        booking_api.cancel_booking_by_psychologist(session, booking_id, psychologist.id)
    with Session(database_engine) as session:
        outcome = booking_api.confirm_held_booking(
            session, booking_id, PaymentResult(payment_reference="ref-late", succeeded=True)
        )
        payable = booking_api.get_payable_booking(session, booking_id)
    assert outcome == booking_api.ConfirmationOutcome.NOT_CONFIRMABLE
    assert payable is None


def test_concurrent_cancellations_cancel_once(database_engine, psychologist):
    booking_id, _ = confirmed_booking(database_engine, psychologist.id)
    barrier = Barrier(2)

    def cancel():
        barrier.wait()
        with Session(database_engine) as session:
            return booking_api.cancel_booking_by_psychologist(session, booking_id, psychologist.id)[0]

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = sorted(executor.map(lambda _: cancel(), range(2)))

    assert outcomes == sorted(
        [booking_api.CancellationOutcome.CANCELLED, booking_api.CancellationOutcome.ALREADY_CANCELLED]
    )


def test_cancellation_and_new_hold_for_the_same_time_do_not_overlap(database_engine, psychologist):
    booking_id, slot_id = confirmed_booking(database_engine, psychologist.id)
    barrier = Barrier(2)

    def cancel():
        barrier.wait()
        with Session(database_engine) as session:
            return booking_api.cancel_booking_by_psychologist(session, booking_id, psychologist.id)[0]

    def hold():
        barrier.wait()
        with Session(database_engine) as session:
            try:
                return booking_api.create_hold(session, slot_id).id
            except booking_api.BookingConflict:
                return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        cancel_future = executor.submit(cancel)
        hold_future = executor.submit(hold)
        assert cancel_future.result() == booking_api.CancellationOutcome.CANCELLED
        new_hold = hold_future.result()

    # The hold either lost the race or was created after the cancellation committed.
    if new_hold is not None:
        assert stored(database_engine, new_hold).status == BookingStatus.HELD
    assert stored(database_engine, booking_id).status == BookingStatus.CANCELLED
