import { ArrowLeft, ArrowRight, Check, ExternalLink, X } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useBoardDecision } from "../../api/mutations";
import { useReviewBoards } from "../../api/queries";
import type { ReviewBoard } from "../../api/types";
import { Card } from "../../components/card";
import { CompanyLogo } from "../../components/company-logo";
import { ErrorBanner } from "../../components/error-banner";
import { PageHeader } from "../../components/page-header";
import { ScoreRing } from "../../components/score-ring";
import { Button } from "../../components/ui/button";
import { Skeleton } from "../../components/ui/skeleton";
import { isWebUrl } from "../../lib/url";
import { t, tNode, tValue } from "../../strings/t";

/** Inputs that take typing, where the shortcut keys must stay out of the way. */
const UNTYPED: ReadonlySet<string> = new Set(["radio", "checkbox", "button", "submit"]);

function isTyping(target: EventTarget | null): boolean {
  if (target instanceof HTMLInputElement) {
    return !UNTYPED.has(target.type);
  }
  return (
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement ||
    (target instanceof HTMLElement && target.isContentEditable)
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs tracking-wide text-muted-foreground uppercase">{label}</dt>
      <dd dir="auto" className="min-w-0 truncate text-sm">
        {children}
      </dd>
    </div>
  );
}

function ExternalText({ url, label }: { url: string; label: string }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 text-sm text-primary hover:underline"
    >
      {label}
      <ExternalLink aria-hidden="true" className="size-3.5" />
    </a>
  );
}

function Pair({ board }: { board: ReviewBoard }) {
  const reduced = useReducedMotion();
  const website = board.company_domain ? `https://${board.company_domain}` : null;
  return (
    <motion.div
      data-testid="review-card"
      data-board-id={board.id}
      className="grid grid-cols-2 gap-4"
      initial={reduced ? false : { opacity: 0, x: 24 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
    >
      <Card className="flex flex-col gap-4">
        <h2 className="text-sm font-medium tracking-wide text-muted-foreground">
          {t("review.company")}
        </h2>
        <div className="flex items-center gap-4">
          <CompanyLogo
            id={board.company_id}
            name={board.company_name}
            hasLogo={board.has_logo}
            size="xl"
          />
          <div className="flex min-w-0 flex-col gap-1">
            <p
              data-testid="review-company"
              dir="auto"
              className="max-w-full self-start truncate text-xl font-semibold"
            >
              {board.company_name}
            </p>
            {website && isWebUrl(website) && (
              <ExternalText url={website} label={board.company_domain ?? t("review.website")} />
            )}
          </div>
        </div>
      </Card>
      <Card className="flex flex-col gap-4">
        <h2 className="text-sm font-medium tracking-wide text-muted-foreground">
          {t("review.board")}
        </h2>
        <div className="flex items-center gap-5">
          {board.match_score !== null && (
            <ScoreRing value={board.match_score} label={t("review.match")} className="size-24" />
          )}
          <dl className="grid min-w-0 flex-1 grid-cols-2 gap-3">
            <Fact label={t("sources.columnSource")}>{tValue("ats", board.ats)}</Fact>
            <Fact label={t("review.token")}>{board.token}</Fact>
            <Fact label={t("review.foundBy")}>{board.found_by}</Fact>
          </dl>
        </div>
        {isWebUrl(board.board_url) && (
          <ExternalText url={board.board_url} label={t("review.openBoard")} />
        )}
        {board.last_error && (
          <p dir="auto" className="truncate text-sm text-destructive" title={board.last_error}>
            {board.last_error}
          </p>
        )}
      </Card>
    </motion.div>
  );
}

/** Every board waiting, with the open one marked; picking one shows it above. */
function Queue({
  items,
  at,
  onSelect,
}: {
  items: readonly ReviewBoard[];
  at: number;
  onSelect: (index: number) => void;
}) {
  return (
    <section className="flex min-h-0 flex-1 flex-col gap-2">
      <h2 className="text-sm font-medium tracking-wide text-muted-foreground">
        {t("review.upNext")}
      </h2>
      <ul
        aria-label={t("review.upNext")}
        className="surface grid min-h-32 flex-1 auto-rows-min grid-cols-2 content-start gap-x-2 gap-y-1 overflow-y-auto rounded-card p-2"
      >
        {items.map((item, index) => (
          <li key={item.id}>
            <button
              type="button"
              data-testid="review-queue-item"
              aria-current={index === at ? "true" : undefined}
              onClick={() => onSelect(index)}
              className="flex w-full items-center gap-3 rounded-lg px-2.5 py-1.5 text-start transition-colors hover:bg-accent aria-[current=true]:bg-accent aria-[current=true]:ring-1 aria-[current=true]:ring-primary/50"
            >
              <CompanyLogo
                id={item.company_id}
                name={item.company_name}
                hasLogo={item.has_logo}
                size="sm"
              />
              <span className="flex min-w-0 flex-1">
                <span dir="auto" className="truncate text-sm font-medium">
                  {item.company_name}
                </span>
              </span>
              <span className="text-xs text-muted-foreground">{tValue("ats", item.ats)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function ReviewScreen() {
  const boards = useReviewBoards();
  const decide = useBoardDecision();
  const [index, setIndex] = useState(0);
  const items = boards.data?.items ?? [];
  const at = Math.min(index, Math.max(0, items.length - 1));
  const current = items[at];

  // A ref, because two key presses can arrive before the next render shows the pending state.
  const deciding = useRef(false);
  const choose = (decision: "approve" | "reject") => {
    if (current === undefined || deciding.current) {
      return;
    }
    deciding.current = true;
    decide.mutate(
      { id: current.id, decision },
      {
        onSettled: () => {
          deciding.current = false;
        },
      },
    );
  };
  const move = (step: number) => {
    setIndex(Math.max(0, Math.min(items.length - 1, at + step)));
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (
        event.repeat ||
        event.ctrlKey ||
        event.metaKey ||
        event.altKey ||
        isTyping(event.target)
      ) {
        return;
      }
      const key = event.key.toLowerCase();
      if (key === "a" || event.code === "KeyA") {
        choose("approve");
      } else if (key === "r" || event.code === "KeyR") {
        choose("reject");
      } else if (key === "arrowright" || key === "arrowdown") {
        move(1);
      } else if (key === "arrowleft" || key === "arrowup") {
        move(-1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <>
      <PageHeader
        title={t("review.title")}
        subtitle={t("review.subtitle")}
        actions={
          boards.data && (
            <span data-testid="review-count" className="text-sm text-muted-foreground tabular-nums">
              {t("review.queue", { count: boards.data.total })}
            </span>
          )
        }
      />
      <ErrorBanner error={boards.error} onRetry={() => void boards.refetch()} />
      {boards.isPending && <Skeleton className="h-64" />}
      {boards.data && current === undefined && (
        <div className="surface mx-auto mt-12 flex max-w-md flex-col items-center gap-3 rounded-card p-10 text-center">
          <Check aria-hidden="true" className="size-10 text-good" />
          <p className="text-lg">{t("review.empty")}</p>
        </div>
      )}
      {current && (
        <>
          <p data-testid="review-question" className="text-lg font-medium">
            {tNode("review.question", {
              company: <bdi key="company">{current.company_name}</bdi>,
            })}
          </p>
          <Pair key={current.id} board={current} />
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="outline"
              size="icon"
              aria-label={t("review.previous")}
              disabled={at === 0}
              onClick={() => move(-1)}
            >
              <ArrowLeft aria-hidden="true" className="size-4 rtl:rotate-180" />
            </Button>
            <span className="text-sm text-muted-foreground tabular-nums">
              {t("review.position", { index: at + 1, total: items.length })}
            </span>
            <Button
              variant="outline"
              size="icon"
              aria-label={t("review.next")}
              disabled={at >= items.length - 1}
              onClick={() => move(1)}
            >
              <ArrowRight aria-hidden="true" className="size-4 rtl:rotate-180" />
            </Button>
            <span className="flex-1" />
            <Button variant="outline" disabled={decide.isPending} onClick={() => choose("reject")}>
              <X aria-hidden="true" className="size-4" />
              {t("review.reject")}
            </Button>
            <Button disabled={decide.isPending} onClick={() => choose("approve")}>
              <Check aria-hidden="true" className="size-4" />
              {t("review.approve")}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">{t("review.shortcuts")}</p>
          <Queue items={items} at={at} onSelect={setIndex} />
        </>
      )}
    </>
  );
}
