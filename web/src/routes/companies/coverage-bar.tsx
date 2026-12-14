import { motion, useReducedMotion } from "motion/react";
import type { CompaniesSummary } from "../../api/types";
import { t } from "../../strings/t";

const PARTS = [
  { key: "board", label: "companies.coverageBoard", color: "bg-brand" },
  { key: "careers_only", label: "companies.coverageCareers", color: "bg-chart-3" },
  { key: "none", label: "companies.coverageNone", color: "bg-muted-foreground/40" },
] as const;

/** One bar split by how companies can be read: board, careers page only, nothing. */
export function CoverageBar({
  summary,
  boardSelected,
  onToggleBoard,
}: {
  summary: CompaniesSummary;
  /** True while the list is filtered to companies with a board. */
  boardSelected: boolean;
  onToggleBoard: () => void;
}) {
  const reduced = useReducedMotion();
  const total = Math.max(1, summary.total);
  return (
    <section
      aria-label={t("companies.coverage")}
      className="surface flex flex-col gap-4 rounded-card p-5"
    >
      <motion.div
        aria-hidden="true"
        className="flex h-3 gap-1"
        initial={reduced ? false : { clipPath: "inset(0 100% 0 0 round 999px)" }}
        animate={{ clipPath: "inset(0 0% 0 0 round 999px)" }}
        transition={{ duration: 0.8, ease: [0.16, 1, 0.3, 1] }}
      >
        {PARTS.map((part) => {
          const count = summary.coverage[part.key];
          return count > 0 ? (
            <span
              key={part.key}
              className={`h-full min-w-2 rounded-full ${part.color}`}
              style={{ flex: `${count} 1 0%` }}
            />
          ) : null;
        })}
      </motion.div>
      <ul className="grid grid-cols-3 gap-4">
        {PARTS.map((part) => {
          const count = summary.coverage[part.key];
          const body = (
            <>
              <span className="flex items-center gap-2 text-sm text-muted-foreground">
                <span aria-hidden="true" className={`size-2.5 rounded-full ${part.color}`} />
                {t(part.label)}
              </span>
              <span className="flex items-baseline gap-2">
                <span className="text-2xl font-semibold tabular-nums">{count}</span>
                <span className="text-sm text-muted-foreground tabular-nums">
                  {Math.round((count / total) * 100)}%
                </span>
              </span>
            </>
          );
          return (
            <li key={part.key}>
              {part.key === "board" ? (
                <button
                  type="button"
                  aria-pressed={boardSelected}
                  onClick={onToggleBoard}
                  className="flex w-full flex-col gap-1 rounded-lg p-2 text-start transition-colors hover:bg-accent aria-pressed:bg-accent aria-pressed:glow"
                >
                  {body}
                </button>
              ) : (
                <div className="flex flex-col gap-1 p-2">{body}</div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
