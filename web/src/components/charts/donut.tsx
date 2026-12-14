import { motion, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";

export interface Slice {
  key: string;
  label: string;
  value: number;
  /** A CSS colour, such as `var(--chart-1)`. */
  color: string;
}

const R = 38;
const C = 2 * Math.PI * R;
const GAP = 1.5;

/** A donut with a legend that names every slice with its number and share, so colour is not alone. */
export function Donut({
  slices,
  label,
  center,
  stacked = false,
}: {
  slices: readonly Slice[];
  label: string;
  /** Shown in the hole. */
  center: ReactNode;
  /** Puts the legend under the donut. */
  stacked?: boolean;
}) {
  const reduced = useReducedMotion();
  const total = slices.reduce((sum, slice) => sum + slice.value, 0);
  let used = 0;
  return (
    <div className={stacked ? "flex flex-col items-center gap-4" : "flex items-center gap-6"}>
      <div className="relative size-32 shrink-0">
        <svg viewBox="0 0 100 100" role="img" aria-label={label} className="size-full -rotate-90">
          <circle cx="50" cy="50" r={R} fill="none" strokeWidth="12" className="stroke-muted" />
          {total > 0 &&
            slices
              .filter((slice) => slice.value > 0)
              .map((slice, index) => {
                const length = (slice.value / total) * C;
                const start = used;
                used += length;
                return (
                  <motion.circle
                    key={slice.key}
                    cx="50"
                    cy="50"
                    r={R}
                    fill="none"
                    strokeWidth="12"
                    stroke={slice.color}
                    strokeDasharray={`${Math.max(0, length - GAP)} ${C}`}
                    strokeDashoffset={-start}
                    initial={reduced ? false : { opacity: 0 }}
                    animate={{ opacity: 1 }}
                    transition={{ duration: 0.5, delay: index * 0.12 }}
                  />
                );
              })}
        </svg>
        <div className="absolute inset-0 grid place-items-center text-center">{center}</div>
      </div>
      <ul className="flex w-full min-w-0 flex-1 flex-col gap-2 text-sm">
        {slices.map((slice) => (
          <li key={slice.key} className="flex items-center gap-2">
            <span
              aria-hidden="true"
              className="size-2.5 shrink-0 rounded-full"
              style={{ background: slice.color }}
            />
            <span className="flex-1 truncate">{slice.label}</span>
            <span className="tabular-nums">{slice.value}</span>
            <span className="w-10 text-end tabular-nums text-muted-foreground">
              {total > 0 ? `${Math.round((slice.value / total) * 100)}%` : "0%"}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
