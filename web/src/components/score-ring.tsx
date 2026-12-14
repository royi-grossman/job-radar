import { motion, useReducedMotion } from "motion/react";
import { useId } from "react";
import { cn } from "@/lib/utils";

const RADIUS = 42;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

/** A ring filled to `value` of `max`, with the rounded number in the middle. */
export function ScoreRing({
  value,
  max = 100,
  label,
  className,
}: {
  value: number;
  max?: number;
  /** Accessible name, such as "Score". */
  label: string;
  className?: string;
}) {
  const gradient = useId();
  const reduced = useReducedMotion();
  const share = Math.max(0, Math.min(1, max > 0 ? value / max : 0));
  const offset = CIRCUMFERENCE * (1 - share);
  return (
    <div className={cn("relative grid size-28 place-items-center", className)}>
      <svg
        viewBox="0 0 100 100"
        role="img"
        aria-label={`${label} ${Math.round(value)}`}
        className="absolute inset-0 -rotate-90"
      >
        <defs>
          <linearGradient id={gradient} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" style={{ stopColor: "var(--brand-from)" }} />
            <stop offset="1" style={{ stopColor: "var(--brand-to)" }} />
          </linearGradient>
        </defs>
        <circle cx="50" cy="50" r={RADIUS} fill="none" strokeWidth="8" className="stroke-muted" />
        <motion.circle
          cx="50"
          cy="50"
          r={RADIUS}
          fill="none"
          strokeWidth="8"
          strokeLinecap="round"
          stroke={`url(#${gradient})`}
          strokeDasharray={CIRCUMFERENCE}
          initial={{ strokeDashoffset: reduced ? offset : CIRCUMFERENCE }}
          animate={{ strokeDashoffset: offset }}
          transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1] }}
          style={{ filter: "drop-shadow(0 0 4px var(--glow))" }}
        />
      </svg>
      <span aria-hidden="true" className="text-3xl font-semibold tabular-nums">
        {Math.round(value)}
      </span>
    </div>
  );
}

/** A thin bar for a score in a table row; the number stays as text beside it. */
export function ScoreBar({
  value,
  max = 100,
  hideValue = false,
}: {
  value: number;
  max?: number;
  hideValue?: boolean;
}) {
  const share = Math.max(0, Math.min(1, max > 0 ? value / max : 0));
  return (
    <span className="flex items-center gap-2">
      {!hideValue && <span className="w-7 text-end tabular-nums">{Math.round(value)}</span>}
      <span
        aria-hidden="true"
        className={`h-1.5 overflow-hidden rounded-full bg-muted ${hideValue ? "w-full" : "w-14"}`}
      >
        <span className="block h-full rounded-full bg-brand" style={{ width: `${share * 100}%` }} />
      </span>
    </span>
  );
}
