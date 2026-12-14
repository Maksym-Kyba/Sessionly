import type { CurrentPsychologist } from "@/api/auth";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { canonicalTimeZone } from "@/utils/format";

/** Summarises the psychologist's profile and links to the profile settings. */
export function ProfileCard({ psychologist }: { psychologist: CurrentPsychologist }) {
  return (
    <Card className="flex flex-col p-6">
      <h2 className="text-xl text-ink">Профіль</h2>
      <dl className="mt-3 space-y-1 text-muted">
        <div>
          <dt className="inline">Ім&apos;я: </dt>
          <dd className="inline font-semibold text-ink">{psychologist.display_name}</dd>
        </div>
        <div>
          <dt className="inline">Часовий пояс: </dt>
          <dd className="inline font-semibold text-ink">{canonicalTimeZone(psychologist.time_zone)}</dd>
        </div>
      </dl>
      <Button href="/dashboard/profile" variant="secondary" size="sm" className="mt-5 self-start">
        Редагувати профіль
      </Button>
    </Card>
  );
}
