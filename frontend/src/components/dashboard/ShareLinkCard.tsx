"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/Button";

/** How long the copy button shows its confirmation before returning to its normal label. */
const COPIED_LABEL_MS = 2000;

/** Absolute URL of the psychologist's public booking page, which they share with clients. */
export function publicBookingUrl(publicId: string): string {
  return `${window.location.origin}/p/${encodeURIComponent(publicId)}`;
}

/** Prominent card with the public booking link that the psychologist sends to clients. */
export function ShareLinkCard({ publicId }: { publicId: string }) {
  const [url, setUrl] = useState("");
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  const resetTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // `window` is only available in the browser, so the absolute URL is built after mounting.
  useEffect(() => {
    setUrl(publicBookingUrl(publicId));
  }, [publicId]);

  // Clears a pending label reset when the card unmounts.
  useEffect(() => {
    return () => {
      if (resetTimer.current) clearTimeout(resetTimer.current);
    };
  }, []);

  async function copyLink() {
    if (resetTimer.current) clearTimeout(resetTimer.current);
    try {
      await navigator.clipboard.writeText(url);
      setCopyState("copied");
      resetTimer.current = setTimeout(() => setCopyState("idle"), COPIED_LABEL_MS);
    } catch {
      setCopyState("failed");
    }
  }

  return (
    <section
      aria-labelledby="share-link-title"
      className="mt-8 rounded-2xl border border-mint-300 bg-mint-100 p-6 sm:p-8"
    >
      <h2 id="share-link-title" className="text-xl text-ink sm:text-2xl">
        Ваше посилання для клієнтів
      </h2>
      <p className="mt-2 text-muted">
        Надішліть це посилання клієнтам, щоб вони могли обрати час і забронювати сесію.
      </p>

      <div className="mt-5 flex flex-col gap-3 lg:flex-row lg:items-center">
        <p className="min-w-0 flex-1 break-all rounded-xl border border-line bg-white px-4 py-3 text-[15px] font-semibold text-ink">
          {url || "…"}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button onClick={copyLink} disabled={!url} className="min-w-[230px]">
            {copyState === "copied" ? "Скопійовано ✓" : "Копіювати посилання"}
          </Button>
          <Button href={`/p/${encodeURIComponent(publicId)}`} variant="ghost">
            Відкрити сторінку
          </Button>
        </div>
      </div>

      <p role="status" className="sr-only">
        {copyState === "copied" ? "Посилання скопійовано." : ""}
      </p>
      {copyState === "failed" && (
        <p role="alert" className="mt-3 text-[13px] text-danger-700">
          Не вдалося скопіювати. Виділіть посилання й скопіюйте його вручну.
        </p>
      )}
    </section>
  );
}
