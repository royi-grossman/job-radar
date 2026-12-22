import { motion, useReducedMotion } from "motion/react";
import { useSyncExternalStore } from "react";
import { AbroadBadge } from "../../components/abroad-badge";
import { AtsBadge } from "../../components/ats-badge";
import { CompanyLogo } from "../../components/company-logo";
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
    <section className="flex flex-col gap-1.5">
      <h2 className="text-sm font-medium tracking-wide text-muted-foreground">
        {t("dashboard.feed")}
      </h2>
      {loading && <Skeleton className="h-24" />}
      {!loading && entries.length === 0 && (
        <p className="text-muted-foreground">{t("dashboard.feedEmpty")}</p>
      )}
      <ul aria-label={t("dashboard.feed")} className="flex flex-col gap-1.5">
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
              className="surface flex w-full items-center gap-3 rounded-xl px-3 py-2 text-start transition-colors hover:bg-accent"
            >
              <CompanyLogo id={posting.company?.id} name={posting.company?.name ?? ""} />
              <span className="flex min-w-0 flex-1 flex-col">
                <span dir="auto" className="max-w-full self-start truncate font-medium">
                  {posting.title}
                </span>
                <span
                  dir="auto"
                  className="max-w-full self-start truncate text-sm text-muted-foreground"
                >
                  {posting.company?.name ?? t("common.none")}
                </span>
              </span>
              {posting.abroad && <AbroadBadge />}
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
