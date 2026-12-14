from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator


class BookingConflict(Exception):
    """Raised when a requested availability interval cannot be reserved."""


@dataclass(frozen=True)
class BookingTerms:
    """Price terms of a slot as the client last saw them."""

    price_minor: int
    currency: str


class BookingTermsChanged(Exception):
    """Raised when a slot's price terms differ from the terms the client confirmed."""

    def __init__(self, current: BookingTerms) -> None:
        super().__init__("Booking terms changed")
        self.current = current


class CancellationOutcome(StrEnum):
    CANCELLED = "CANCELLED"
    ALREADY_CANCELLED = "ALREADY_CANCELLED"
    NOT_FOUND = "NOT_FOUND"
    NOT_CANCELLABLE = "NOT_CANCELLABLE"


class ConfirmationOutcome(StrEnum):
    CONFIRMED = "CONFIRMED"
    ALREADY_CONFIRMED = "ALREADY_CONFIRMED"
    EXPIRED = "EXPIRED"
    NOT_CONFIRMABLE = "NOT_CONFIRMABLE"


@dataclass(frozen=True)
class BookingHold:
    id: UUID
    availability_slot_id: UUID
    psychologist_id: UUID
    starts_at: datetime
    ends_at: datetime
    session_duration_minutes: int
    price_minor: int
    currency: str
    status: str
    created_at: datetime
    hold_expires_at: datetime


@dataclass(frozen=True)
class PayableBooking:
    booking_id: UUID
    amount_minor: int
    currency: str
    hold_expires_at: datetime


@dataclass(frozen=True)
class PaymentResult:
    payment_reference: str | None
    succeeded: bool


@dataclass(frozen=True)
class PublicBookingCreation:
    id: UUID
    availability_slot_id: UUID
    psychologist_id: UUID
    starts_at: datetime
    ends_at: datetime
    session_duration_minutes: int
    price_minor: int
    currency: str
    status: str
    created_at: datetime
    hold_expires_at: datetime
    client_access_token: str | None
    access_token_expires_at: datetime | None
    idempotent_replay: bool


@dataclass(frozen=True)
class ClientBooking:
    id: UUID
    status: str
    starts_at: datetime
    ends_at: datetime
    session_duration_minutes: int
    price_minor: int
    currency: str
    hold_expires_at: datetime
    created_at: datetime


@dataclass(frozen=True)
class PsychologistBooking:
    id: UUID
    status: str
    starts_at: datetime
    ends_at: datetime
    client_name: str | None
    client_email: str | None
    session_duration_minutes: int
    price_minor: int
    currency: str
    created_at: datetime


@dataclass(frozen=True)
class CalendarBooking:
    """A confirmed session as exposed to calendar synchronisation: times only, no client data."""

    id: UUID
    psychologist_id: UUID
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True)
class PsychologistBookingPage:
    items: list[PsychologistBooking]
    total: int
    limit: int
    offset: int


CLIENT_NAME_MAX_LENGTH = 200


class PublicBookingCreateRequest(BaseModel):
    slot_id: UUID
    booking_verification_token: str = Field(min_length=32, max_length=256)
    # Optional for compatibility with clients that predate the field. The public booking page
    # always sends it. Blank values are stored as no name.
    client_name: str | None = Field(default=None, max_length=CLIENT_NAME_MAX_LENGTH)
    # Price terms the client confirmed. Optional for compatibility; when sent, both are required
    # and the hold is rejected if the slot's current terms differ.
    expected_price_minor: int | None = Field(default=None, ge=0)
    expected_currency: str | None = Field(default=None, min_length=3, max_length=3)

    @model_validator(mode="after")
    def require_complete_expected_terms(self) -> "PublicBookingCreateRequest":
        if (self.expected_price_minor is None) != (self.expected_currency is None):
            raise ValueError("expected_price_minor and expected_currency must be sent together")
        return self

    def expected_terms(self) -> BookingTerms | None:
        if self.expected_price_minor is None or self.expected_currency is None:
            return None
        return BookingTerms(self.expected_price_minor, self.expected_currency)

    @field_validator("client_name")
    @classmethod
    def normalise_client_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalised = " ".join(value.split())
        return normalised or None


class PublicBookingCreatedRead(BaseModel):
    id: UUID
    status: str
    slot_id: UUID
    starts_at: datetime
    ends_at: datetime
    session_duration_minutes: int
    price_minor: int
    currency: str
    created_at: datetime
    hold_expires_at: datetime
    client_access_token: str | None
    client_access_token_expires_at: datetime | None
    idempotent_replay: bool
    payment_stage: str = "awaiting_payment_integration"


class BookingAccessTokenRecoveryRequest(BaseModel):
    booking_verification_token: str = Field(min_length=32, max_length=256)


class BookingAccessTokenRead(BaseModel):
    client_access_token: str
    expires_at: datetime


class ClientBookingRead(BaseModel):
    id: UUID
    status: str
    starts_at: datetime
    ends_at: datetime
    session_duration_minutes: int
    price_minor: int
    currency: str
    created_at: datetime
    hold_expires_at: datetime


class PsychologistBookingRead(BaseModel):
    id: UUID
    status: str
    starts_at: datetime
    ends_at: datetime
    client_name: str | None
    client_email: str | None
    session_duration_minutes: int
    price_minor: int
    currency: str
    created_at: datetime


class PsychologistBookingPageRead(BaseModel):
    items: list[PsychologistBookingRead]
    total: int
    limit: int
    offset: int
