import { Button } from "@/components/ui/Button";

type PaymentActionProps = {
  /** Formatted amount shown on the button. */
  amountLabel: string;
  /** Starts the payment. When omitted, the button is disabled and payment is shown as unavailable. */
  onPay?: () => void;
  /**
   * Simulates a declined payment. Shown only with the development mock payments, for demos and
   * testing; no money moves in either case.
   */
  onSimulateFailure?: () => void;
  pending?: boolean;
};

/** Payment call to action for a held booking. */
export function PaymentAction({
  amountLabel,
  onPay,
  onSimulateFailure,
  pending = false,
}: PaymentActionProps) {
  const available = onPay !== undefined;

  return (
    <div className="flex flex-col gap-2">
      <Button fullWidth disabled={!available || pending} onClick={onPay}>
        {pending ? "Оплата…" : `Оплатити ${amountLabel}`}
      </Button>
      {available && onSimulateFailure && (
        <button
          type="button"
          disabled={pending}
          onClick={onSimulateFailure}
          className="self-center text-[13px] text-muted underline underline-offset-2 hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
        >
          Тестова оплата: імітувати відмову
        </button>
      )}
      {!available && (
        <p className="text-center text-[13px] text-muted">
          Оплата зараз недоступна. Спробуйте пізніше або зверніться до психолога напряму.
        </p>
      )}
    </div>
  );
}
