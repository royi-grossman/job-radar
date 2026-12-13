import { motion, useReducedMotion } from "motion/react";
import { useSyncExternalStore } from "react";
import { AtsBadge } from "../../components/ats-badge";
import { Skeleton } from "../../components/ui/skeleton";
import { VerdictChip } from "../../components/verdict-chip";
import { useServices } from "../../services";
import { t } from "../../strings/t";

export function LiveFeed({
  loading,
  onOpen,
}: {
  /** True while the postings the feed starts with are on their way. */
  loading: boolean;
  onOpen: (postingId: number) => void;
}) {
  const { feed } = useServices();
  const reduced = useReducedMotion();
  const entries = useSyncExternalStore(feed.subscribe, feed.entries);

  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-lg font-semibold">{t("dashboard.feed")}</h2>
      {loading && <Skeleton className="h-24" />}
      {!loading && entries.length === 0 && (
        <p className="text-muted-foreground">{t("dashboard.feedEmpty")}</p>
      )}
      <ul aria-label={t("dashboard.feed")} className="flex flex-col gap-2">
        {entries.map(({ posting, fresh }) => (
          <motion.li
            key={posting.id}
            data-testid="feed-item"
            data-posting-id={posting.id}
            data-enter={fresh ? "slide" : "none"}
            initial={fresh && !reduced ? { opacity: 0, y: -16 } : false}
            animate={{ opacity: 1, y: 0 }}
          >
            <button
              type="button"
              onClick={() => onOpen(posting.id)}
              className="flex w-full items-center gap-3 rounded-lg border bg-card p-3 text-start hover:bg-accent"
            >
              <span dir="auto" className="flex-1 truncate font-medium">
                {posting.title}
              </span>
              <span dir="auto" className="text-muted-foreground">
                {posting.company?.name ?? t("common.none")}
              </span>
              <AtsBadge ats={posting.ats} />
              <VerdictChip
                verdict={posting.verdict}
                factsMissing={posting.facts_missing}
                method={posting.method}
              />
            </button>
          </motion.li>
        ))}
      </ul>
    </section>
  );
}
