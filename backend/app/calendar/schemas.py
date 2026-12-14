from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class CalendarConnectionRead(BaseModel):
    """`available` is false when the server has no Google Calendar configuration."""

    available: bool
    status: Literal["NOT_CONNECTED", "ACTIVE", "NEEDS_RECONNECT"]
    calendar_name: str
    connected_at: datetime | None
