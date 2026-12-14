import { API_BASE_URL } from "@/config/api";
import { ApiError } from "@/api/errors";

export type CalendarConnectionStatus = "NOT_CONNECTED" | "ACTIVE" | "NEEDS_RECONNECT";

/** The psychologist's Google Calendar connection as returned by `GET /api/v1/calendar/connection`. */
export type CalendarConnection = {
  /** False when the server has no Google Calendar configuration; the feature is then hidden. */
  available: boolean;
  status: CalendarConnectionStatus;
  /** Name of the secondary calendar that Sessionly creates in the psychologist's Google account. */
  calendar_name: string;
  connected_at: string | null;
};

const CONNECTION_ROUTE = "/api/v1/calendar/connection";

export async function getCalendarConnection(): Promise<CalendarConnection> {
  const response = await fetch(`${API_BASE_URL}${CONNECTION_ROUTE}`, {
    credentials: "include",
    cache: "no-store",
  });
  if (!response.ok) {
    throw new ApiError(`GET ${CONNECTION_ROUTE}`, response.status);
  }
  return (await response.json()) as CalendarConnection;
}

/** Disconnects Google Calendar. Events already added stay in the psychologist's calendar. */
export async function disconnectCalendar(csrfToken: string): Promise<void> {
  const response = await fetch(`${API_BASE_URL}${CONNECTION_ROUTE}`, {
    method: "DELETE",
    credentials: "include",
    headers: { "X-CSRF-Token": csrfToken },
  });
  // 404 means it was already disconnected, which is the desired state.
  if (!response.ok && response.status !== 404) {
    throw new ApiError(`DELETE ${CONNECTION_ROUTE}`, response.status);
  }
}
