import { motion, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";

export interface BarRow {
  key: string;
  label: ReactNode;
  value: number;
}

/** Horizontal bars with the name and the number as text, longest first as given. */
export function BarList({
  rows,
  label,
  onSelect,
}: {
  rows: readonly BarRow[];
  label: string;
  onSelect?: (key: string) => void;
}) {
  const reduced = useReducedMotion();
  const max = Math.max(1, ...rows.map((row) => row.value));
  return (
    <ul aria-label={label} className="flex flex-col gap-2.5">
      {rows.map((row, index) => {
        const inner = (
          <>
            <span className="flex min-w-0 items-center justify-between gap-3 text-sm">
              <span dir="auto" className="truncate">
                {row.label}
              </span>
              <span className="tabular-nums text-muted-foreground">{row.value}</span>
            </span>
            <span aria-hidden="true" className="h-2 overflow-hidden rounded-full bg-muted">
              <motion.span
                className="block h-full rounded-full bg-brand"
                initial={reduced ? false : { width: 0 }}
                animate={{ width: `${(row.value / max) * 100}%` }}
                transition={{ duration: 0.6, delay: index * 0.04, ease: [0.16, 1, 0.3, 1] }}
              />
            </span>
          </>
        );
        return (
          <li key={row.key}>
            {onSelect ? (
              <button
                type="button"
                onClick={() => onSelect(row.key)}
                className="flex w-full flex-col gap-1.5 rounded-md text-start hover:opacity-80"
              >
                {inner}
              </button>
            ) : (
              <div className="flex flex-col gap-1.5">{inner}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
