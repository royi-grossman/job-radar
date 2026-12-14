import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "../../components/ui/button";
import { Checkbox } from "../../components/ui/checkbox";
import { Input } from "../../components/ui/input";
import { t, tNode, tValue } from "../../strings/t";
import { ATS_VALUES, type JobsSearch, ROLE_FAMILIES, VERDICTS } from "../search";

interface FiltersProps {
  search: JobsSearch;
  /** The filtered company's name; its id until a row names it. */
  companyName: string;
  /** `replace` overwrites the history entry instead of adding one. */
  onChange: (changes: Partial<JobsSearch>, replace?: boolean) => void;
}

const CHECK = "flex items-center gap-1.5";
const ROW = "flex flex-wrap items-center gap-x-5 gap-y-2";
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const FIRST_DATE = "2000-01-01";

export function CheckGroup<T extends string>({
  legend,
  values,
  selected,
  label,
  onChange,
  hideLegend = false,
}: {
  legend: string;
  values: readonly T[];
  selected: readonly T[] | undefined;
  label: (value: T) => string;
  onChange: (selected: T[] | undefined) => void;
  hideLegend?: boolean;
}) {
  return (
    <fieldset className="flex flex-wrap items-center gap-2">
      <legend className={hideLegend ? "sr-only" : "float-start me-1 text-muted-foreground"}>
        {legend}
      </legend>
      {values.map((value) => (
        <label key={value} className={CHECK}>
          <Checkbox
            checked={selected?.includes(value) ?? false}
            onChange={(event) => {
              const next = values.filter((other) =>
                other === value ? event.target.checked : selected?.includes(other),
              );
              onChange(next.length > 0 ? next : undefined);
            }}
          />
          {label(value)}
        </label>
      ))}
    </fieldset>
  );
}

function DateFilter({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string;
  value: string | undefined;
  min?: string;
  max?: string;
  onChange: (value: string | undefined) => void;
}) {
  // A year is typed digit by digit (0002, 0020, ...), so only a plausible date reaches the URL.
  const [text, setText] = useState(value ?? "");
  useEffect(() => setText(value ?? ""), [value]);
  return (
    <label className={CHECK}>
      <span className="text-muted-foreground">{label}</span>
      <Input
        type="date"
        className={`h-8 w-28 px-1.5 text-xs tabular-nums ${text === "" ? "text-muted-foreground" : ""}`}
        value={text}
        min={min}
        max={max}
        onChange={(event) => {
          const typed = event.target.value;
          setText(typed);
          if (typed === "") {
            onChange(undefined);
          } else if (DATE.test(typed) && typed >= FIRST_DATE) {
            onChange(typed);
          }
        }}
      />
    </label>
  );
}

export function Filters({ search, companyName, onChange }: FiltersProps) {
  return (
    <div className="surface flex flex-col gap-2 rounded-xl px-3.5 py-2.5 text-sm">
      <div className={ROW}>
        <CheckGroup
          legend={t("jobs.verdict")}
          values={VERDICTS}
          selected={search.verdict}
          label={(value) => t(`verdict.${value}`)}
          onChange={(verdict) => onChange({ verdict })}
        />
        <details>
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
            {t("jobs.roleFamily")}
          </summary>
          <CheckGroup
            hideLegend
            legend={t("jobs.roleFamily")}
            values={ROLE_FAMILIES}
            selected={search.role_family}
            label={(value) => tValue("roleFamily", value)}
            onChange={(role_family) => onChange({ role_family })}
          />
        </details>
        <CheckGroup
          legend={t("jobs.hiringSystem")}
          values={ATS_VALUES}
          selected={search.ats}
          label={(value) => tValue("ats", value)}
          onChange={(ats) => onChange({ ats })}
        />
      </div>
      <div className={ROW}>
        <DateFilter
          label={t("jobs.seenSince")}
          value={search.seen_since}
          max={search.seen_until}
          onChange={(seen_since) => onChange({ seen_since }, true)}
        />
        <DateFilter
          label={t("jobs.seenUntil")}
          value={search.seen_until}
          min={search.seen_since}
          onChange={(seen_until) => onChange({ seen_until }, true)}
        />
        <label className={CHECK}>
          <Checkbox
            checked={search.include_closed ?? false}
            onChange={(event) => onChange({ include_closed: event.target.checked || undefined })}
          />
          {t("jobs.includeClosed")}
        </label>
        <label className={CHECK}>
          <Checkbox
            checked={search.include_abroad ?? false}
            onChange={(event) => onChange({ include_abroad: event.target.checked || undefined })}
          />
          {t("jobs.includeAbroad")}
        </label>
        {search.company !== undefined && (
          <span
            data-testid="company-filter-chip"
            className="flex items-center gap-1 rounded-full border px-2"
          >
            <span>{tNode("jobs.companyChip", { name: <bdi key="name">{companyName}</bdi> })}</span>
            <Button
              variant="ghost"
              size="sm"
              aria-label={t("jobs.removeCompany")}
              onClick={() => onChange({ company: undefined })}
            >
              <X aria-hidden="true" className="size-3" />
            </Button>
          </span>
        )}
      </div>
    </div>
  );
}
