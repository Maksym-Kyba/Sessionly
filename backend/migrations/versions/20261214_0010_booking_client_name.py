"""Store the client's full name with a booking.

Revision ID: 20261214_0010
Revises: 20261122_0009
Create Date: 2026-12-14
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261214_0010"
down_revision: Union[str, None] = "20261122_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable because bookings created before this revision have no name.
    op.add_column("bookings", sa.Column("client_name", sa.String(length=200)))


def downgrade() -> None:
    op.drop_column("bookings", "client_name")
