import { useEffect, useState } from "react";
import type { LabelBody, RoleFamily } from "../../api/types";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Select } from "../../components/ui/select";
import { t, tValue } from "../../strings/t";
import { ROLE_FAMILIES } from "../search";

type Choice = LabelBody["verdict"];

const CHOICES = [
  ["fit", "label.fit"],
  ["unfit", "label.unfit"],
  ["unclear", "label.unclear"],
] as const;

// By the character typed or by the physical key, so they also work on a Hebrew layout.
const SHORTCUTS: ReadonlyMap<string, Choice> = new Map([
  ["1", "fit"],
  ["2", "unfit"],
  ["3", "unclear"],
  ["Digit1", "fit"],
  ["Digit2", "unfit"],
  ["Digit3", "unclear"],
  ["Numpad1", "fit"],
  ["Numpad2", "unfit"],
  ["Numpad3", "unclear"],
]);

const WHOLE = /^\d+$/;
const MAX_YEARS = 50;
/** Inputs that take no typing, so shortcuts stay on while they have focus. */
const UNTYPED: ReadonlySet<string> = new Set(["radio", "checkbox", "button", "submit"]);

function isTyping(target: EventTarget | null): boolean {
  if (target instanceof HTMLInputElement) {
    return !UNTYPED.has(target.type);
  }
  return target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement;
}

export interface LabelFormProps {
  /** The saved label when correcting one; nothing is filled in otherwise. */
  initial?: LabelBody;
  busy: boolean;
  canGoBack: boolean;
  onSave: (body: LabelBody) => void;
  onSkip: () => void;
  onPrevious: () => void;
}

export function LabelForm(props: LabelFormProps) {
  const { initial, busy, canGoBack, onSave, onSkip, onPrevious } = props;
  const [verdict, setVerdict] = useState<Choice | "">(initial?.verdict ?? "");
  const [family, setFamily] = useState<string>(initial?.role_family ?? "");
  const [years, setYears] = useState(initial?.min_years?.toString() ?? "");
  const trimmed = years.trim();
  const notWhole = trimmed !== "" && !WHOLE.test(trimmed);
  const tooHigh = !notWhole && Number(trimmed) > MAX_YEARS;
  const invalid = notWhole || tooHigh;
  const complete = verdict !== "" && family !== "" && !invalid;

  const save = () => {
    if (verdict !== "" && complete && !busy) {
      onSave({
        verdict,
        role_family: family as RoleFamily,
        min_years: trimmed === "" ? null : Number(trimmed),
      });
    }
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.repeat || busy) {
        return;
      }
      // Saving types nothing, so it works from the fields too.
      if (event.ctrlKey || event.metaKey) {
        if (event.key === "Enter") {
          event.preventDefault();
          save();
        }
        return;
      }
      if (event.altKey || isTyping(event.target)) {
        return;
      }
      const choice = SHORTCUTS.get(event.key) ?? SHORTCUTS.get(event.code);
      if (choice !== undefined) {
        setVerdict(choice);
      } else if (event.key === "s" || event.key === "S" || event.code === "KeyS") {
        onSkip();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <form
      className="surface h-fit rounded-card p-5"
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      <fieldset disabled={busy} className="flex flex-col gap-3">
        <div role="radiogroup" aria-label={t("label.verdict")} className="grid grid-cols-3 gap-2">
          {CHOICES.map(([value, key]) => (
            <label
              key={value}
              className="flex cursor-pointer items-center justify-center rounded-lg border bg-muted/40 px-2 py-2 text-sm transition-colors hover:bg-accent has-checked:border-primary has-checked:bg-accent has-checked:font-medium has-checked:text-primary has-focus-visible:ring-2 has-focus-visible:ring-ring"
            >
              <input
                type="radio"
                name="verdict"
                value={value}
                checked={verdict === value}
                onChange={() => setVerdict(value)}
                className="sr-only"
              />
              {t(key)}
            </label>
          ))}
        </div>
        <label className="flex flex-col gap-1 text-sm">
          {t("label.roleFamily")}
          <Select value={family} onChange={(event) => setFamily(event.target.value)}>
            <option value="">{t("label.chooseRoleFamily")}</option>
            {ROLE_FAMILIES.map((value) => (
              <option key={value} value={value}>
                {tValue("roleFamily", value)}
              </option>
            ))}
          </Select>
        </label>
        <div className="flex flex-col gap-1 text-sm">
          <label className="flex flex-col gap-1">
            {t("label.minYears")}
            <Input
              inputMode="numeric"
              value={years}
              placeholder={t("label.minYearsHint")}
              aria-invalid={invalid}
              onChange={(event) => setYears(event.target.value)}
            />
          </label>
          {invalid && (
            <span className="text-destructive">
              {tooHigh ? t("label.minYearsTooHigh") : t("label.minYearsInvalid")}
            </span>
          )}
        </div>
        <div className="flex gap-2">
          <Button type="submit" disabled={!complete || busy}>
            {t("label.save")}
          </Button>
          <Button variant="outline" disabled={busy} onClick={onSkip}>
            {t("label.skip")}
          </Button>
          <Button variant="ghost" disabled={!canGoBack || busy} onClick={onPrevious}>
            {t("label.previous")}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">{t("label.shortcuts")}</p>
      </fieldset>
    </form>
  );
}
