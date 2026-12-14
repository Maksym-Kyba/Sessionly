from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.accounts.dependencies import get_current_psychologist_id
from app.calendar import service
from app.calendar.google_client import GoogleCalendarClient
from app.calendar.models import ConnectionStatus
from app.calendar.schemas import CalendarConnectionRead
from app.calendar.service import CalendarConnectFailed, CalendarNotConfigured, SessionFactory
from app.core.config import settings
from app.core.database import SessionLocal, get_db

router = APIRouter(prefix="/api/v1/calendar", tags=["calendar"])


def get_calendar_client() -> GoogleCalendarClient:
    try:
        return service.default_client(settings)
    except CalendarNotConfigured as exc:
        raise HTTPException(
            status_code=503, detail="Google Calendar integration is not configured"
        ) from exc


def get_optional_calendar_client() -> GoogleCalendarClient | None:
    try:
        return service.default_client(settings)
    except CalendarNotConfigured:
        return None


def get_session_factory() -> SessionFactory:
    """Background synchronisation opens its own sessions after the request has finished."""
    return SessionLocal


def callback_psychologist_id(
    request: Request, session: Session = Depends(get_db)
) -> UUID | None:
    """Resolve the signed-in psychologist, or None so that the callback can redirect instead."""
    try:
        return get_current_psychologist_id(request, session)
    except HTTPException:
        return None


def _return_redirect(**query_values: str) -> RedirectResponse:
    url = settings.frontend_calendar_return_url
    if not url or url not in settings.frontend_auth_redirect_allowlist:
        raise HTTPException(status_code=503, detail="Calendar redirect is not configured")
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(query_values)
    target = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
    response = RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(
        key=settings.calendar_oauth_cookie_name,
        path=settings.calendar_oauth_cookie_path,
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/google/connect")
def connect_google_calendar(
    psychologist_id: UUID = Depends(get_current_psychologist_id),
    session: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        authorization_url, browser_binding = service.begin_connect(
            session, settings, psychologist_id
        )
    except CalendarNotConfigured as exc:
        raise HTTPException(
            status_code=503, detail="Google Calendar integration is not configured"
        ) from exc
    response = RedirectResponse(authorization_url, status_code=status.HTTP_302_FOUND)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.set_cookie(
        key=settings.calendar_oauth_cookie_name,
        value=browser_binding,
        max_age=600,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        path=settings.calendar_oauth_cookie_path,
    )
    return response


@router.get("/google/callback")
def google_calendar_callback(
    request: Request,
    background_tasks: BackgroundTasks,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    session: Session = Depends(get_db),
    session_factory: SessionFactory = Depends(get_session_factory),
    client: GoogleCalendarClient | None = Depends(get_optional_calendar_client),
    psychologist_id: UUID | None = Depends(callback_psychologist_id),
) -> RedirectResponse:
    if psychologist_id is None:
        return _return_redirect(calendar_error="session")
    if client is None:
        return _return_redirect(calendar_error="unavailable")
    if not state:
        return _return_redirect(calendar_error="failed")
    try:
        service.complete_connect(
            session,
            settings,
            client,
            psychologist_id,
            state,
            request.cookies.get(settings.calendar_oauth_cookie_name),
            None if error else code,
        )
    except CalendarNotConfigured:
        return _return_redirect(calendar_error="unavailable")
    except CalendarConnectFailed:
        return _return_redirect(calendar_error="cancelled" if error else "failed")
    except (SQLAlchemyError, ValueError, TypeError):
        session.rollback()
        return _return_redirect(calendar_error="failed")
    # Upcoming confirmed sessions are added to the new calendar after the redirect is sent.
    background_tasks.add_task(_safe_sync, session_factory, client, psychologist_id)
    return _return_redirect(calendar="connected")


@router.get("/connection", response_model=CalendarConnectionRead)
def get_calendar_connection(
    response: Response,
    background_tasks: BackgroundTasks,
    psychologist_id: UUID = Depends(get_current_psychologist_id),
    session: Session = Depends(get_db),
    session_factory: SessionFactory = Depends(get_session_factory),
    client: GoogleCalendarClient | None = Depends(get_optional_calendar_client),
) -> CalendarConnectionRead:
    response.headers["Cache-Control"] = "no-store"
    info = service.connection_info(session, settings, psychologist_id)
    if info.status == ConnectionStatus.ACTIVE and client is not None:
        # Retry any session that could not be added earlier, for example during a Google outage.
        background_tasks.add_task(_safe_sync, session_factory, client, psychologist_id)
    return CalendarConnectionRead(
        available=info.available,
        status=info.status,
        calendar_name=service.CALENDAR_SUMMARY,
        connected_at=info.connected_at,
    )


def _safe_sync(
    session_factory: SessionFactory, client: GoogleCalendarClient, psychologist_id: UUID
) -> None:
    try:
        service.sync_psychologist(session_factory, settings, client, psychologist_id)
    except Exception:
        service.logger.warning("Google Calendar synchronisation failed; it will be retried later")


@router.delete("/connection", status_code=status.HTTP_204_NO_CONTENT)
def delete_calendar_connection(
    psychologist_id: UUID = Depends(get_current_psychologist_id),
    session: Session = Depends(get_db),
    client: GoogleCalendarClient = Depends(get_calendar_client),
) -> Response:
    if not service.disconnect(session, settings, client, psychologist_id):
        raise HTTPException(status_code=404, detail="Google Calendar is not connected")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
