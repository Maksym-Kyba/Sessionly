"""Add Google Calendar connections and synchronised booking events.

Revision ID: 20261122_0008
Revises: 20261118_0007
Create Date: 2026-11-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261122_0008"
down_revision: Union[str, None] = "20261118_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "calendar_connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "psychologist_id",
            sa.Uuid(),
            sa.ForeignKey("psychologists.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("refresh_token_encrypted", sa.String(2048), nullable=False),
        sa.Column("google_calendar_id", sa.String(1024), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column(
            "connected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("psychologist_id", name="uq_calendar_connections_psychologist"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'NEEDS_RECONNECT')", name="ck_calendar_connections_status"
        ),
    )
    op.create_table(
        "calendar_oauth_transactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "psychologist_id",
            sa.Uuid(),
            sa.ForeignKey("psychologists.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("state_hash", sa.String(64), nullable=False),
        sa.Column("browser_binding_hash", sa.String(64), nullable=False),
        sa.Column("pkce_verifier_encrypted", sa.String(1024), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("state_hash", name="uq_calendar_oauth_transactions_state_hash"),
    )
    op.create_index(
        "ix_calendar_oauth_transactions_expires_at", "calendar_oauth_transactions", ["expires_at"]
    )
    op.create_table(
        "calendar_booking_events",
        sa.Column(
            "booking_id",
            sa.Uuid(),
            sa.ForeignKey("bookings.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "psychologist_id",
            sa.Uuid(),
            sa.ForeignKey("psychologists.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("google_calendar_id", sa.String(1024), nullable=False),
        sa.Column("google_event_id", sa.String(1024), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_calendar_booking_events_psychologist", "calendar_booking_events", ["psychologist_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_calendar_booking_events_psychologist", table_name="calendar_booking_events")
    op.drop_table("calendar_booking_events")
    op.drop_index(
        "ix_calendar_oauth_transactions_expires_at", table_name="calendar_oauth_transactions"
    )
    op.drop_table("calendar_oauth_transactions")
    op.drop_table("calendar_connections")
