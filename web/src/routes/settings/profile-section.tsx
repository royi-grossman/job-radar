import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import { useResetProfile, useSaveProfile } from "../../api/mutations";
import { useProfile } from "../../api/queries";
import type { Profile, RoleFamily } from "../../api/types";
import { Card } from "../../components/card";
import { ErrorBanner } from "../../components/error-banner";
import { Button } from "../../components/ui/button";
import { Checkbox } from "../../components/ui/checkbox";
import { Input } from "../../components/ui/input";
import { en } from "../../strings/en";
import { t, tValue } from "../../strings/t";

const FAMILIES = (Object.keys(en.roleFamily) as RoleFamily[]).filter(
  (family) => family !== "unknown",
);
const LEVELS = ["entry", "mid", "senior"] as const;
const NOT_DIGIT = /\D/g;
const WHOLE = /^\d{1,3}$/;
const MAX_YEARS = 100;
const CHECK = "flex cursor-pointer items-center gap-2 text-sm";

function toggle(values: readonly string[], value: string, on: boolean): string[] {
  return on
    ? [...values.filter((other) => other !== value), value]
    : values.filter((v) => v !== value);
}

function ProfileForm({ profile }: { profile: Profile }) {
  const save = useSaveProfile();
  const reset = useResetProfile();
  const [families, setFamilies] = useState<string[]>(profile.target_families);
  const [levels, setLevels] = useState<string[]>(profile.seniority);
  const [minYears, setMinYears] = useState(String(profile.min_years));
  const [maxYears, setMaxYears] = useState(
    profile.max_years === null ? "" : String(profile.max_years),
  );

  const minOk = WHOLE.test(minYears) || minYears === "";
  const maxOk = WHOLE.test(maxYears) || maxYears === "";
  const min = minYears === "" ? 0 : Number(minYears);
  const max = maxYears === "" ? null : Number(maxYears);
  const minProblem = minOk && min <= MAX_YEARS ? null : t("settings.yearsWhole");
  const maxProblem = maxOk && (max ?? 0) <= MAX_YEARS ? null : t("settings.yearsWhole");
  const orderProblem =
    minProblem === null && maxProblem === null && max !== null && max < min
      ? t("settings.yearsOrder")
      : null;
  let problem: string | null = null;
  if (families.length === 0) {
    problem = t("settings.pickFamily");
  } else if (levels.length === 0) {
    problem = t("settings.pickSeniority");
  } else if (minProblem !== null || maxProblem !== null || orderProblem !== null) {
    problem = minProblem ?? maxProblem ?? orderProblem;
  }
  const isYearsProblem = problem !== null && problem === (minProblem ?? maxProblem ?? orderProblem);
  const busy = save.isPending || reset.isPending;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (problem !== null) {
      return;
    }
    save.mutate(
      {
        target_families: families.toSorted(),
        seniority: levels.toSorted(),
        min_years: min,
        max_years: max,
      },
      {
        onSuccess: () => toast.success(t("settings.saved")),
        onError: () => toast.error(t("settings.saveFailed")),
      },
    );
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">{t("settings.families")}</legend>
        <div className="grid grid-cols-2 gap-x-4 gap-y-2">
          {FAMILIES.map((family) => (
            <label key={family} className={CHECK}>
              <Checkbox
                checked={families.includes(family)}
                onChange={(event) =>
                  setFamilies((now) => toggle(now, family, event.target.checked))
                }
              />
              {tValue("roleFamily", family)}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">{t("settings.seniority")}</legend>
        <div className="flex gap-4">
          {LEVELS.map((level) => (
            <label key={level} className={CHECK}>
              <Checkbox
                checked={levels.includes(level)}
                onChange={(event) => setLevels((now) => toggle(now, level, event.target.checked))}
              />
              {tValue("seniority", level)}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="flex gap-4">
        <label className="flex flex-col gap-1 text-sm font-medium">
          {t("settings.minYears")}
          <Input
            type="text"
            inputMode="numeric"
            value={minYears}
            placeholder={t("settings.minYearsPlaceholder")}
            aria-invalid={minProblem !== null}
            aria-describedby={minProblem !== null ? "min-years-problem" : undefined}
            onChange={(event) => setMinYears(event.target.value.replace(NOT_DIGIT, ""))}
            className="w-28"
          />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium">
          {t("settings.maxYears")}
          <Input
            type="text"
            inputMode="numeric"
            value={maxYears}
            placeholder={t("settings.noMaxYears")}
            aria-invalid={maxProblem !== null}
            aria-describedby={maxProblem !== null ? "max-years-problem" : undefined}
            onChange={(event) => setMaxYears(event.target.value.replace(NOT_DIGIT, ""))}
            className="w-28"
          />
        </label>
      </div>
      <div aria-live="polite" className="flex flex-col gap-1">
        {minProblem !== null && (
          <p id="min-years-problem" className="text-sm text-destructive">
            {minProblem}
          </p>
        )}
        {maxProblem !== null && (
          <p id="max-years-problem" className="text-sm text-destructive">
            {maxProblem}
          </p>
        )}
        {orderProblem !== null && <p className="text-sm text-destructive">{orderProblem}</p>}
      </div>
      {problem !== null && !isYearsProblem && <p className="text-sm text-destructive">{problem}</p>}
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={busy || problem !== null}>
          {t("settings.save")}
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={busy || profile.is_default}
          onClick={() =>
            reset.mutate(undefined, {
              onSuccess: () => toast.success(t("settings.resetDone")),
              onError: () => toast.error(t("settings.saveFailed")),
            })
          }
        >
          {t("settings.reset")}
        </Button>
        {profile.is_default && (
          <span className="text-sm text-muted-foreground">{t("settings.isDefault")}</span>
        )}
      </div>
    </form>
  );
}

export function ProfileSection() {
  const profile = useProfile();
  return (
    <Card className="flex max-w-xl flex-col gap-4">
      <div>
        <h2 className="font-medium">{t("settings.profile")}</h2>
        <p className="text-sm text-muted-foreground">{t("settings.profileHint")}</p>
      </div>
      <ErrorBanner error={profile.error} onRetry={() => void profile.refetch()} />
      {profile.data !== undefined && (
        <ProfileForm key={JSON.stringify(profile.data)} profile={profile.data} />
      )}
    </Card>
  );
}
