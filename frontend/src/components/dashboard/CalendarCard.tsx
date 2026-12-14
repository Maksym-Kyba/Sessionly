"use client";

import { useEffect, useState } from "react";

import {
  type CalendarConnection,
  disconnectCalendar,
  getCalendarConnection,
} from "@/api/calendar";
import { errorStatus } from "@/api/errors";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { GOOGLE_CALENDAR_CONNECT_URL } from "@/config/api";

type Message = { tone: "ok" | "error"; text: string };

/** Messages for the `calendar` and `calendar_error` parameters set by the backend callback. */
const CALLBACK_MESSAGES: Record<string, Message> = {
  connected: {
    tone: "ok",
    text: "Google Календар підключено. Підтверджені сесії з'являтимуться в окремому календарі.",
  },
  cancelled: { tone: "error", text: "Підключення скасовано." },
  session: {
    tone: "error",
    text: "Сесія в Sessionly завершилася. Увійдіть знову й повторіть підключення.",
  },
  unavailable: { tone: "error", text: "Інтеграція з Google Календарем зараз недоступна." },
  failed: { tone: "error", text: "Не вдалося підключити Google Календар. Спробуйте ще раз." },
};

/** Reads and removes the callback result from the address bar, so a reload does not repeat it. */
function takeCallbackMessage(): Message | null {
  const url = new URL(window.location.href);
  const connected = url.searchParams.get("calendar");
  const error = url.searchParams.get("calendar_error");
  if (connected === null && error === null) return null;
  url.searchParams.delete("calendar");
  url.searchParams.delete("calendar_error");
  window.history.replaceState(null, "", url.pathname + url.search + url.hash);
  if (connected === "connected") return CALLBACK_MESSAGES.connected;
  return CALLBACK_MESSAGES[error ?? ""] ?? CALLBACK_MESSAGES.failed;
}

/**
 * Lets the psychologist connect Google Calendar. Sessionly then creates its own calendar in their
 * Google account and adds every confirmed session to it. Other calendars are never read.
 */
export function CalendarCard({ csrfToken }: { csrfToken: string }) {
  const [connection, setConnection] = useState<CalendarConnection | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [message, setMessage] = useState<Message | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setMessage(takeCallbackMessage());
    getCalendarConnection()
      .then(setConnection)
      .catch(() => setLoadFailed(true));
  }, []);

  async function handleDisconnect() {
    setBusy(true);
    setMessage(null);
    try {
      await disconnectCalendar(csrfToken);
      setConnection((current) =>
        current ? { ...current, status: "NOT_CONNECTED", connected_at: null } : current,
      );
      setMessage({
        tone: "ok",
        text: "Google Календар відключено. Уже додані сесії залишаються у вашому календарі.",
      });
    } catch (error) {
      const status = errorStatus(error);
      setMessage({
        tone: "error",
        text:
          status === 401 || status === 403
            ? "Сесія застаріла. Оновіть сторінку й спробуйте ще раз."
            : "Не вдалося відключити календар. Спробуйте пізніше.",
      });
    } finally {
      setBusy(false);
      setConfirming(false);
    }
  }

  // The integration is hidden when the server is not configured for it.
  if (connection && !connection.available) return null;

  const calendarName = connection?.calendar_name ?? "Sessionly";

  return (
    <Card className="mt-6 p-6 sm:p-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl text-ink">Google Календар</h2>
        {connection?.status === "ACTIVE" && <Badge tone="mint">Підключено</Badge>}
        {connection?.status === "NEEDS_RECONNECT" && (
          <Badge tone="warning">Потрібно підключити знову</Badge>
        )}
      </div>

      {loadFailed && (
        <p role="alert" className="mt-4 rounded-xl bg-danger-50 px-4 py-3 text-danger-700">
          Не вдалося перевірити підключення календаря. Оновіть сторінку або спробуйте пізніше.
        </p>
      )}

      {!connection && !loadFailed && <p className="mt-4 text-muted">Завантаження…</p>}

      {connection?.status === "NOT_CONNECTED" && (
        <p className="mt-3 text-muted">
          Підключіть Google Календар, і кожна підтверджена сесія автоматично з&apos;явиться в
          окремому календарі «{calendarName}». Sessionly не бачить інших ваших календарів і подій.
        </p>
      )}
      {connection?.status === "ACTIVE" && (
        <p className="mt-3 text-muted">
          Підтверджені сесії додаються в календар «{calendarName}» у вашому Google Календарі.
          Подія містить лише час сесії, без даних клієнта.
        </p>
      )}
      {connection?.status === "NEEDS_RECONNECT" && (
        <p className="mt-3 text-muted">
          Sessionly втратив доступ до календаря «{calendarName}», тому нові сесії туди не
          додаються. Підключіть календар знову — пропущені сесії буде додано.
        </p>
      )}

      {message && (
        <p
          role={message.tone === "error" ? "alert" : "status"}
          className={
            message.tone === "error"
              ? "mt-4 rounded-xl bg-danger-50 px-4 py-3 text-danger-700"
              : "mt-4 rounded-xl bg-mint-100 px-4 py-3 text-ink"
          }
        >
          {message.text}
        </p>
      )}

      {connection && (
        <div className="mt-5 flex flex-wrap items-center gap-2">
          {connection.status !== "ACTIVE" && (
            // Prefetching would start a consent request, so the link is followed only on click.
            <Button href={GOOGLE_CALENDAR_CONNECT_URL} prefetch={false} size="sm">
              {connection.status === "NEEDS_RECONNECT"
                ? "Підключити знову"
                : "Підключити Google Календар"}
            </Button>
          )}
          {connection.status !== "NOT_CONNECTED" && !confirming && (
            <Button variant="ghost" size="sm" onClick={() => setConfirming(true)}>
              Відключити
            </Button>
          )}
          {confirming && (
            <>
              <span className="text-[15px] text-ink">Відключити календар?</span>
              <Button size="sm" onClick={handleDisconnect} disabled={busy}>
                {busy ? "Відключення…" : "Так, відключити"}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setConfirming(false)}
                disabled={busy}
              >
                Скасувати
              </Button>
            </>
          )}
        </div>
      )}
    </Card>
  );
}
