from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from app.core.database import Base


class ConnectionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    NEEDS_RECONNECT = "NEEDS_RECONNECT"


class CalendarConnection(Base):
    """A psychologist's Google Calendar authorisation and the calendar Sessionly created."""

    __tablename__ = "calendar_connections"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    psychologist_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("psychologists.id", ondelete="RESTRICT"), nullable=False
    )
    refresh_token_encrypted: Mapped[str] = mapped_column(String(2048), nullable=False)
    google_calendar_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ConnectionStatus.ACTIVE
    )
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("psychologist_id", name="uq_calendar_connections_psychologist"),
        CheckConstraint(
            "status IN ('ACTIVE', 'NEEDS_RECONNECT')", name="ck_calendar_connections_status"
        ),
    )


class CalendarOAuthTransaction(Base):
    """One pending Google consent request, bound to a psychologist session and a browser."""

    __tablename__ = "calendar_oauth_transactions"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    psychologist_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("psychologists.id", ondelete="CASCADE"), nullable=False
    )
    state_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    browser_binding_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    pkce_verifier_encrypted: Mapped[str] = mapped_column(String(1024), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("state_hash", name="uq_calendar_oauth_transactions_state_hash"),
        Index("ix_calendar_oauth_transactions_expires_at", "expires_at"),
    )


class CalendarBookingEvent(Base):
    """Records that a confirmed booking was added to the psychologist's Sessionly calendar."""

    __tablename__ = "calendar_booking_events"

    booking_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("bookings.id", ondelete="RESTRICT"), primary_key=True
    )
    psychologist_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("psychologists.id", ondelete="RESTRICT"), nullable=False
    )
    google_calendar_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    google_event_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_calendar_booking_events_psychologist", "psychologist_id"),
    )
