import { motion, useReducedMotion } from "motion/react";

export interface FunnelStage {
  key: string;
  label: string;
  value: number;
}

const MIN_SHARE = 4;

/** Stages that each narrow the one before: a bar per stage, its number, and its share of the stage above. */
export function Funnel({ stages, label }: { stages: readonly FunnelStage[]; label: string }) {
  const reduced = useReducedMotion();
  const top = Math.max(1, stages[0]?.value ?? 1);
  return (
    <ol aria-label={label} className="flex flex-col gap-3.5">
      {stages.map((stage, index) => {
        const previous = stages[index - 1]?.value ?? 0;
        const share = Math.max(MIN_SHARE, (stage.value / top) * 100);
        return (
          <li key={stage.key} data-testid="funnel-stage" className="flex flex-col gap-1.5">
            <span className="flex items-baseline justify-between gap-3 text-sm">
              <span className="truncate text-muted-foreground">{stage.label}</span>
              <span className="flex items-baseline gap-2">
                {index > 0 && previous > 0 && (
                  <span className="text-xs text-muted-foreground tabular-nums">
                    {Math.round((stage.value / previous) * 100)}%
                  </span>
                )}
                <span className="text-lg font-semibold tabular-nums">
                  {stage.value.toLocaleString("en-US")}
                </span>
              </span>
            </span>
            <span aria-hidden="true" className="h-3 overflow-hidden rounded-full bg-muted">
              <motion.span
                className="block h-full rounded-full bg-brand"
                style={{ opacity: 1 - index * 0.18 }}
                initial={reduced ? false : { width: 0 }}
                animate={{ width: `${share}%` }}
                transition={{ duration: 0.7, delay: index * 0.12, ease: [0.16, 1, 0.3, 1] }}
              />
            </span>
          </li>
        );
      })}
    </ol>
  );
}
