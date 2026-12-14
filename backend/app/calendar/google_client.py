"""Minimal Google OAuth and Calendar API client used by the calendar module.

Only the narrow `calendar.app.created` scope is requested: Sessionly can create its own secondary
calendar and manage events in it, but cannot read the psychologist's other calendars or events.
Provider response bodies are never included in exceptions, so tokens cannot leak into logs.
"""

from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote, urlencode

import httpx

GOOGLE_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
GOOGLE_CALENDAR_API = "https://www.googleapis.com/calendar/v3"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.app.created"
REQUEST_TIMEOUT_SECONDS = 8.0


class GoogleCalendarError(Exception):
    """A temporary failure; the operation may be retried later."""


class GoogleAuthorizationRevoked(GoogleCalendarError):
    """The refresh token no longer works; the psychologist must reconnect."""


class GoogleCalendarMissing(GoogleCalendarError):
    """The Sessionly calendar was deleted or is no longer accessible."""


@dataclass(frozen=True)
class CalendarEvent:
    event_id: str
    summary: str
    description: str
    starts_at_iso: str
    ends_at_iso: str
    time_zone: str


class GoogleCalendarClient(Protocol):
    def exchange_code(self, code: str, verifier: str) -> tuple[str, str]:
        """Return (refresh_token, access_token) and require the calendar scope to be granted."""

    def refresh_access_token(self, refresh_token: str) -> str: ...

    def create_calendar(self, access_token: str, summary: str, time_zone: str) -> str: ...

    def insert_event(self, access_token: str, calendar_id: str, event: CalendarEvent) -> None:
        """Insert an event; an event that already exists with the same ID counts as success."""

    def delete_event(self, access_token: str, calendar_id: str, event_id: str) -> None:
        """Delete an event; an event that is already gone counts as success."""

    def revoke(self, token: str) -> None: ...


def authorization_url(
    client_id: str, redirect_uri: str, state: str, code_challenge: str
) -> str:
    parameters = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": CALENDAR_SCOPE,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        # Offline access with forced consent so that Google always returns a refresh token.
        "access_type": "offline",
        "prompt": "consent select_account",
    }
    return f"{GOOGLE_AUTHORIZATION_ENDPOINT}?{urlencode(parameters)}"


class HttpGoogleCalendarClient:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri

    def _post(self, url: str, **kwargs) -> httpx.Response:
        try:
            return httpx.post(url, timeout=REQUEST_TIMEOUT_SECONDS, **kwargs)
        except httpx.HTTPError as exc:
            raise GoogleCalendarError("Google request failed") from exc

    def exchange_code(self, code: str, verifier: str) -> tuple[str, str]:
        response = self._post(
            GOOGLE_TOKEN_ENDPOINT,
            data={
                "code": code,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "redirect_uri": self._redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
        )
        if response.status_code != 200:
            raise GoogleAuthorizationRevoked("Google rejected the authorisation code")
        body = response.json()
        refresh_token = body.get("refresh_token")
        access_token = body.get("access_token")
        granted = str(body.get("scope", "")).split()
        if not refresh_token or not access_token or CALENDAR_SCOPE not in granted:
            raise GoogleAuthorizationRevoked("Calendar access was not granted")
        return refresh_token, access_token

    def refresh_access_token(self, refresh_token: str) -> str:
        response = self._post(
            GOOGLE_TOKEN_ENDPOINT,
            data={
                "refresh_token": refresh_token,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "grant_type": "refresh_token",
            },
        )
        if response.status_code in (400, 401):
            raise GoogleAuthorizationRevoked("Google refresh token is no longer valid")
        if response.status_code != 200:
            raise GoogleCalendarError("Google token refresh failed")
        access_token = response.json().get("access_token")
        if not access_token:
            raise GoogleCalendarError("Google token refresh returned no access token")
        return access_token

    def create_calendar(self, access_token: str, summary: str, time_zone: str) -> str:
        response = self._post(
            f"{GOOGLE_CALENDAR_API}/calendars",
            headers={"Authorization": f"Bearer {access_token}"},
            json={"summary": summary, "timeZone": time_zone},
        )
        if response.status_code in (401, 403):
            raise GoogleAuthorizationRevoked("Google refused to create the calendar")
        if response.status_code != 200:
            raise GoogleCalendarError("Google calendar creation failed")
        calendar_id = response.json().get("id")
        if not calendar_id:
            raise GoogleCalendarError("Google returned no calendar ID")
        return calendar_id

    def insert_event(self, access_token: str, calendar_id: str, event: CalendarEvent) -> None:
        response = self._post(
            f"{GOOGLE_CALENDAR_API}/calendars/{quote(calendar_id, safe='')}/events",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "id": event.event_id,
                "summary": event.summary,
                "description": event.description,
                "start": {"dateTime": event.starts_at_iso, "timeZone": event.time_zone},
                "end": {"dateTime": event.ends_at_iso, "timeZone": event.time_zone},
                "transparency": "opaque",
                "reminders": {"useDefault": True},
            },
        )
        if response.status_code in (200, 409):
            return
        if response.status_code == 401:
            raise GoogleAuthorizationRevoked("Google rejected the access token")
        if response.status_code == 404:
            raise GoogleCalendarMissing("The Sessionly calendar is not accessible")
        # 403 and 429 usually mean rate limits, so they are retried like other failures.
        raise GoogleCalendarError("Google event creation failed")

    def delete_event(self, access_token: str, calendar_id: str, event_id: str) -> None:
        url = (
            f"{GOOGLE_CALENDAR_API}/calendars/{quote(calendar_id, safe='')}"
            f"/events/{quote(event_id, safe='')}"
        )
        try:
            response = httpx.delete(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as exc:
            raise GoogleCalendarError("Google request failed") from exc
        # 404 and 410: the event or the whole calendar was already deleted in Google.
        if response.status_code in (200, 204, 404, 410):
            return
        if response.status_code == 401:
            raise GoogleAuthorizationRevoked("Google rejected the access token")
        raise GoogleCalendarError("Google event deletion failed")

    def revoke(self, token: str) -> None:
        try:
            self._post(GOOGLE_REVOKE_ENDPOINT, data={"token": token})
        except GoogleCalendarError:
            # Best effort: the local connection is removed even if Google is unreachable.
            pass
