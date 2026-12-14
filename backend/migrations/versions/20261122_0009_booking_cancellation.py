"""Allow psychologists to cancel confirmed bookings.

Revision ID: 20261122_0009
Revises: 20261122_0008
Create Date: 2026-11-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261122_0009"
down_revision: Union[str, None] = "20261122_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("cancelled_at", sa.DateTime(timezone=True)))
    op.drop_constraint("ck_bookings_status", "bookings", type_="check")
    op.create_check_constraint(
        "ck_bookings_status",
        "bookings",
        "status IN ('HELD', 'CONFIRMED', 'EXPIRED', 'CANCELLED')",
    )
    op.create_check_constraint(
        "ck_bookings_cancelled_at",
        "bookings",
        "(status = 'CANCELLED') = (cancelled_at IS NOT NULL)",
    )


def downgrade() -> None:
    # Cancelled bookings cannot be represented by the earlier schema, so downgrading fails while
    # any exist instead of silently turning them back into active bookings.
    op.drop_constraint("ck_bookings_cancelled_at", "bookings", type_="check")
    op.drop_constraint("ck_bookings_status", "bookings", type_="check")
    op.create_check_constraint(
        "ck_bookings_status", "bookings", "status IN ('HELD', 'CONFIRMED', 'EXPIRED')"
    )
    op.drop_column("bookings", "cancelled_at")
