"use client";

import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import {
  type ClientBooking,
  getClientBooking,
  getLatestPayment,
  PaymentManualReviewError,
  payBookingMock,
} from "@/api/booking";
import { errorStatus } from "@/api/errors";
import { BookingPageShell, Notice } from "@/components/booking/BookingPageShell";
import { PaymentAction } from "@/components/booking/PaymentAction";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import {
  isBookingAccessMemoryOnly,
  loadBookingAccess,
  newIdempotencyKey,
  type StoredBookingAccess,
} from "@/utils/clientBookingStorage";
import { browserTimeZone, formatCountdown, formatPrice, formatSlot } from "@/utils/format";

type LoadState =
  | { status: "loading" }
  | { status: "no-access" }
  | { status: "error" }
  | { status: "ready"; booking: ClientBooking; access: StoredBookingAccess };

/** Outcome of the latest payment attempt that the page has to explain to the client. */
type PaymentState =
  | { status: "idle" }
  | { status: "paying" }
  | { status: "failed" }
  | { status: "manual-review" }
  | { status: "not-payable" }
  | { status: "unavailable" }
  | { status: "error" };

/** Status shown to the client; a held booking past its deadline is displayed as expired. */
type DisplayStatus = "HELD" | "CONFIRMED" | "EXPIRED" | "CANCELLED";

const statusLabels: Record<DisplayStatus, { label: string; tone: BadgeTone }> = {
  HELD: { label: "Очікує оплати", tone: "warning" },
  CONFIRMED: { label: "Підтверджено", tone: "mint" },
  EXPIRED: { label: "Час бронювання минув", tone: "danger" },
  CANCELLED: { label: "Скасовано", tone: "danger" },
};

/** Ticks once per second and returns the current time in milliseconds. */
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return now;
}

/** Booking status page for a client, authorised by the access token stored in this browser. */
export default function BookingStatusPage() {
  const { id } = useParams<{ id: string }>();
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [reloadCounter, setReloadCounter] = useState(0);
  const [payment, setPayment] = useState<PaymentState>({ status: "idle" });
  // One key per payment attempt. It is reused when retrying after a network error, so that the
  // backend replays the stored result instead of charging twice, and replaced after a definitive
  // failed result, so that the client can try again.
  const paymentKey = useRef<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const access = loadBookingAccess(id);
    if (!access) {
      setState({ status: "no-access" });
      return;
    }
    Promise.all([
      getClientBooking(id, access.token),
      // The payment state only refines the page, so a failed request falls back to the booking
      // alone; a manual review is then still reported when the client tries to pay.
      getLatestPayment(id, access.token).catch(() => null),
    ])
      .then(([booking, latestPayment]) => {
        if (cancelled) return;
        // An earlier payment that awaits manual review must be shown right away, without offering
        // the payment button again.
        if (booking && latestPayment?.payment_status === "manual_review") {
          setPayment({ status: "manual-review" });
        }
        setState(booking ? { status: "ready", booking, access } : { status: "no-access" });
      })
      .catch(() => {
        if (!cancelled) setState({ status: "error" });
      });
    return () => {
      cancelled = true;
    };
  }, [id, reloadCounter]);

  const isHeld = state.status === "ready" && state.booking.status === "HELD";
  const now = useNow(isHeld);

  if (state.status === "loading") {
    return (
      <BookingPageShell>
        <p className="text-muted">Завантаження…</p>
      </BookingPageShell>
    );
  }

  if (state.status === "no-access") {
    return (
      <BookingPageShell>
        <Card className="mx-auto max-w-xl p-8 text-center">
          <h1 className="text-3xl">Бронювання недоступне</h1>
          <p className="mt-3 text-muted">
            Не вдалося відкрити це бронювання. Сторінка доступна лише в тому браузері, у якому ви
            бронювали час. Якщо потрібна допомога, зверніться до психолога напряму.
          </p>
        </Card>
      </BookingPageShell>
    );
  }

  if (state.status === "error") {
    return (
      <BookingPageShell>
        <Card className="mx-auto flex max-w-xl flex-col items-center gap-4 p-8 text-center">
          <h1 className="text-3xl">Не вдалося завантажити бронювання</h1>
          <p className="text-muted">Перевірте з’єднання з інтернетом і спробуйте ще раз.</p>
          <Button variant="ghost" onClick={() => setReloadCounter((value) => value + 1)}>
            Спробувати ще раз
          </Button>
        </Card>
      </BookingPageShell>
    );
  }

  const { booking, access } = state;

  /**
   * Pays with the development mock. `failure` simulates a declined payment for demos and testing;
   * it uses its own key, because the backend rejects a key reused for a different result.
   */
  async function handlePay(result: "success" | "failure" = "success") {
    if (payment.status === "paying") return;
    let key: string;
    if (result === "success") {
      paymentKey.current ??= newIdempotencyKey();
      key = paymentKey.current;
    } else {
      key = newIdempotencyKey();
    }
    setPayment({ status: "paying" });
    try {
      const outcome = await payBookingMock(booking.id, access.token, key, result);
      if (outcome.payment_status === "succeeded") {
        paymentKey.current = null;
        setPayment({ status: "idle" });
        setReloadCounter((value) => value + 1);
      } else if (outcome.payment_status === "manual_review") {
        setPayment({ status: "manual-review" });
        setReloadCounter((value) => value + 1);
      } else if (outcome.payment_status === "failed") {
        paymentKey.current = null;
        setPayment({ status: "failed" });
      } else {
        setPayment({ status: "error" });
      }
    } catch (error) {
      const status = errorStatus(error);
      if (error instanceof PaymentManualReviewError) {
        // An earlier payment awaits manual review; the client must not pay again.
        setPayment({ status: "manual-review" });
      } else if (status === 409) {
        // Already confirmed, expired, or another attempt is in progress: show the current state.
        setPayment({ status: "not-payable" });
        setReloadCounter((value) => value + 1);
      } else if (status === 404) {
        setPayment({ status: "unavailable" });
      } else {
        setPayment({ status: "error" });
      }
    }
  }
  const timeZone = access.timeZone || browserTimeZone() || "UTC";
  const remainingMs = new Date(booking.hold_expires_at).getTime() - now;
  const displayStatus: DisplayStatus =
    booking.status === "HELD" && remainingMs <= 0 ? "EXPIRED" : booking.status;
  const price = formatPrice(booking.price_minor, booking.currency);
  const statusBadge = statusLabels[displayStatus];

  return (
    <BookingPageShell>
      <Card className="mx-auto flex max-w-xl flex-col gap-6 p-6 sm:p-8">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-[13px] font-bold uppercase tracking-wide text-muted">Бронювання</p>
            <h1 className="mt-1 text-3xl">{access.psychologistName}</h1>
          </div>
          <Badge tone={statusBadge.tone}>{statusBadge.label}</Badge>
        </div>

        <dl className="grid gap-3 rounded-xl bg-mint-50 px-4 py-4 text-[15px]">
          <div>
            <dt className="text-[13px] font-bold text-muted">Дата й час</dt>
            <dd className="font-bold first-letter:uppercase">
              {formatSlot(booking.starts_at, booking.ends_at, timeZone)}
            </dd>
            <dd className="text-[13px] text-muted">Часовий пояс: {timeZone}</dd>
          </div>
          <div className="flex gap-8">
            <div>
              <dt className="text-[13px] font-bold text-muted">Тривалість</dt>
              <dd className="font-bold">{booking.session_duration_minutes} хв</dd>
            </div>
            <div>
              <dt className="text-[13px] font-bold text-muted">Вартість</dt>
              <dd className="font-bold">{price}</dd>
            </div>
          </div>
        </dl>

        {isBookingAccessMemoryOnly(booking.id) && displayStatus !== "EXPIRED" && (
          <Notice tone="warning">
            Ваш браузер не дозволяє сайту зберігати дані, тому доступ до бронювання є лише в цій
            вкладці. Не оновлюйте й не закривайте її, доки не завершите оплату: інакше відкрити
            бронювання знову не вийде, і з оплатою доведеться звертатися до психолога.
          </Notice>
        )}

        {displayStatus === "HELD" && payment.status !== "manual-review" && (
          <>
            <div className="text-center">
              <p className="text-muted">Час заброньовано для вас ще</p>
              <p className="font-display text-5xl" aria-live="off">
                {formatCountdown(remainingMs)}
              </p>
              <p className="mt-1 text-[13px] text-muted">
                Оплатіть консультацію до завершення відліку, інакше бронювання буде скасовано.
              </p>
            </div>
            {payment.status === "failed" && (
              <Notice tone="danger">Оплата не пройшла. Спробуйте ще раз.</Notice>
            )}
            {payment.status === "not-payable" && (
              <Notice tone="warning">
                Це бронювання вже не можна оплатити. Ми оновили його статус.
              </Notice>
            )}
            {payment.status === "error" && (
              <Notice tone="danger">
                Не вдалося провести оплату. Перевірте з’єднання з інтернетом і спробуйте ще раз.
              </Notice>
            )}
            {/* After a 404 the payment endpoint is disabled, so the button stays disabled. */}
            <PaymentAction
              amountLabel={price}
              onPay={payment.status === "unavailable" ? undefined : () => handlePay("success")}
              onSimulateFailure={
                payment.status === "unavailable" ? undefined : () => handlePay("failure")
              }
              pending={payment.status === "paying"}
            />
          </>
        )}

        {payment.status === "manual-review" && displayStatus !== "CONFIRMED" && (
          <Notice tone="warning">
            Оплату отримано, але бронювання не вдалося підтвердити автоматично, тому вона
            потребує ручної перевірки. Повторно оплачувати не потрібно: психолог перевірить оплату
            та зв’яжеться з вами щодо запису або повернення коштів.
          </Notice>
        )}

        {displayStatus === "EXPIRED" && payment.status !== "manual-review" && (
          <div className="flex flex-col gap-4">
            <Notice tone="warning">
              15 хвилин на оплату минули, тому цей час знову доступний для запису. Ви можете обрати
              новий час.
            </Notice>
            <Button href={`/p/${encodeURIComponent(access.psychologistPublicId)}`}>Обрати новий час</Button>
          </div>
        )}

        {displayStatus === "CONFIRMED" && (
          <Notice>Консультацію підтверджено. Психолог чекає на вас у призначений час.</Notice>
        )}

        {displayStatus === "CANCELLED" && (
          <Notice tone="warning">
            Психолог скасував цю консультацію. Щодо нового часу чи повернення коштів зв’яжіться з
            психологом напряму.
          </Notice>
        )}

        <p className="text-[13px] text-muted">
          Скасування чи перенесення консультації узгоджуйте напряму з психологом.
        </p>
      </Card>
    </BookingPageShell>
  );
}
