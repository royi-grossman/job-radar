import { Activity, AlertTriangle, CircleCheck, CircleDashed, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useCompaniesSummary, useSources } from "../../api/queries";
import type { RunOut, SourceOut } from "../../api/types";
import { Card, CardTitle } from "../../components/card";
import { CountUp } from "../../components/count-up";
import { ErrorBanner } from "../../components/error-banner";
import { PageHeader } from "../../components/page-header";
import { Reveal } from "../../components/reveal";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Skeleton } from "../../components/ui/skeleton";
import { formatDateTime, formatRelative } from "../../lib/format";
import { t, tValue } from "../../strings/t";

/** Statuses that count as a success; a 304 means nothing changed, which is fine. */
const OK_STATUSES: ReadonlySet<string> = new Set(["ok", "success", "succeeded", "not_modified"]);
const STRIP_LENGTH = 30;
const TABLE_ROWS = 10;
const DAY_MS = 24 * 60 * 60 * 1000;

type Health = "healthy" | "degraded" | "failing" | "idle";

/** Failing means nothing has worked lately; some errors beside a recent success is degraded. */
function healthOf(source: SourceOut): Health {
  if (source.runs === 0 && source.last_run_at === null) {
    return "idle";
  }
  if (source.last_error === null && source.failures === 0) {
    return "healthy";
  }
  if (source.last_ok_at === null) {
    return source.last_error === null ? "healthy" : "failing";
  }
  const lastRun = source.last_run_at === null ? 0 : Date.parse(source.last_run_at);
  const stale = lastRun - Date.parse(source.last_ok_at) >= DAY_MS;
  if (stale && source.last_error !== null) {
    return "failing";
  }
  return source.last_error !== null || hasBadBoards(source) ? "degraded" : "healthy";
}

const GOOD_BOARDS: ReadonlySet<string> = new Set(["ok", "approved", "pending_review"]);
function hasBadBoards(source: SourceOut): boolean {
  return Object.keys(source.boards).some((status) => !GOOD_BOARDS.has(status));
}

const HEALTH = {
  healthy: { icon: CircleCheck, className: "border-good text-good", key: "sources.healthy" },
  degraded: { icon: TriangleAlert, className: "border-warn text-warn", key: "sources.degraded" },
  failing: {
    icon: AlertTriangle,
    className: "border-destructive text-destructive",
    key: "sources.failing",
  },
  idle: { icon: CircleDashed, className: "text-muted-foreground", key: "sources.idle" },
} as const;

/** A readable label for a run status; unknown values lose their underscores. */
function statusLabel(status: string): string {
  const known = tValue("runStatus", status);
  if (known !== status) {
    return known;
  }
  const spaced = status.replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function statusClass(status: string): string {
  if (status === "not_modified") {
    return "border-border text-muted-foreground";
  }
  return OK_STATUSES.has(status) ? "border-good text-good" : "border-destructive text-destructive";
}

function HealthBadge({ health }: { health: Health }) {
  const { icon: Icon, className, key } = HEALTH[health];
  return (
    <Badge data-testid="source-health" data-health={health} className={className}>
      <Icon aria-hidden="true" className="size-3.5" />
      {t(key)}
    </Badge>
  );
}

function Counter({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs tracking-wide text-muted-foreground uppercase">{label}</dt>
      <dd className="text-xl font-semibold tabular-nums">
        <CountUp value={value} />
      </dd>
    </div>
  );
}

/** The latest runs of one source as bars: tall for a success, short for a failure, with the counts as text. */
function RunStrip({ name, runs }: { name: string; runs: readonly RunOut[] }) {
  const latest = runs.slice(0, STRIP_LENGTH).reverse();
  const failed = latest.filter((run) => !OK_STATUSES.has(run.status)).length;
  return (
    <div className="flex flex-col gap-1.5">
      <div
        role="img"
        aria-label={t("sources.stripLabel", { name })}
        className="flex h-5 items-end gap-0.5"
      >
        {latest.map((run) => (
          <span
            key={run.id}
            title={`${formatDateTime(run.started_at)}: ${statusLabel(run.status)}`}
            className={
              OK_STATUSES.has(run.status)
                ? `h-5 w-1.5 rounded-full bg-good ${run.status === "not_modified" ? "opacity-50" : ""}`
                : "h-2.5 w-1.5 rounded-full bg-destructive"
            }
          />
        ))}
      </div>
      <p className="text-xs text-muted-foreground tabular-nums">
        {latest.length - failed} {t("sources.ok")} · {failed} {t("sources.error")}
      </p>
    </div>
  );
}

function SourceCard({
  source,
  runs,
  companies,
}: {
  source: SourceOut;
  runs: readonly RunOut[];
  /** Set for the company dataset, which has no postings or runs to count. */
  companies?: number;
}) {
  const name = tValue("sourceName", source.key);
  const now = new Date();
  const dataset = companies !== undefined;
  return (
    <Card data-testid="source-card" data-source={source.key} className="flex h-full flex-col gap-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Activity aria-hidden="true" className="size-4 text-primary" />
          {name}
        </h2>
        <HealthBadge health={healthOf(source)} />
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
        {dataset ? (
          <Counter label={t("sources.companies")} value={companies} />
        ) : (
          <>
            <Counter label={t("sources.openPostings")} value={source.postings_open} />
            <Counter label={t("sources.inIsrael")} value={source.postings_israel} />
            <Counter label={t("sources.runs")} value={source.runs} />
            <Counter label={t("sources.failures")} value={source.failures} />
          </>
        )}
      </dl>
      {Object.keys(source.boards).length > 0 && (
        <ul aria-label={t("sources.boards")} className="flex flex-wrap gap-1.5">
          {Object.entries(source.boards).map(([status, count]) => (
            <li key={status}>
              <Badge className="bg-muted/60 tabular-nums">
                {tValue("boardStatus", status)} {count}
              </Badge>
            </li>
          ))}
        </ul>
      )}
      {runs.length > 0 && !dataset && <RunStrip name={name} runs={runs} />}
      <div className="mt-auto flex flex-col text-sm text-muted-foreground">
        <p>
          {dataset ? t("sources.lastSync") : t("sources.lastRun")}:{" "}
          {source.last_run_at ? formatRelative(source.last_run_at, now) : t("common.never")}
        </p>
        {!dataset && source.last_ok_at && (
          <p>
            {t("sources.lastOk")}: {formatRelative(source.last_ok_at, now)}
          </p>
        )}
      </div>
      {source.last_error && (
        <p dir="auto" className="truncate text-sm text-destructive" title={source.last_error}>
          {source.last_error}
        </p>
      )}
    </Card>
  );
}

export function SourcesScreen() {
  const sources = useSources();
  const summary = useCompaniesSummary();
  const [showAll, setShowAll] = useState(false);
  const data = sources.data;
  const allRuns = data?.recent_runs ?? [];
  const shownRuns = showAll ? allRuns : allRuns.slice(0, TABLE_ROWS);
  // A fast client can round every duration to zero; the column then says nothing.
  const showDuration = allRuns.some((run) => run.duration_ms !== null && run.duration_ms > 0);
  return (
    <>
      <PageHeader title={t("sources.title")} subtitle={t("sources.subtitle")} />
      <ErrorBanner error={sources.error} onRetry={() => void sources.refetch()} />
      {sources.isPending && (
        <div className="grid grid-cols-4 gap-4">
          {[0, 1, 2, 3].map((key) => (
            <Skeleton key={key} className="h-56" />
          ))}
        </div>
      )}
      {data && (
        <>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            {data.sources.map((source, index) => (
              <Reveal key={source.key} index={index} className="h-full">
                <SourceCard
                  source={source}
                  runs={data.recent_runs.filter((run) => run.source === source.key)}
                  companies={
                    source.key === "techmap" || source.key === "companies"
                      ? (summary.data?.total ?? source.items_new)
                      : undefined
                  }
                />
              </Reveal>
            ))}
          </div>

          <section className="flex flex-col gap-3">
            <CardTitle>{t("sources.events")}</CardTitle>
            {data.events.length === 0 ? (
              <p className="text-muted-foreground">{t("sources.eventsEmpty")}</p>
            ) : (
              <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
                {data.events.map((topic) => (
                  <li
                    key={topic.topic}
                    data-testid="event-topic"
                    className="surface rounded-card p-4"
                  >
                    <p className="truncate font-medium">{topic.topic}</p>
                    <dl className="mt-2 flex gap-6 text-sm">
                      <div>
                        <dt className="text-muted-foreground">{t("sources.waiting")}</dt>
                        <dd className="text-lg font-semibold tabular-nums">{topic.waiting}</dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">{t("sources.sent")}</dt>
                        <dd className="text-lg font-semibold tabular-nums">{topic.sent}</dd>
                      </div>
                    </dl>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="flex flex-col gap-3">
            <CardTitle>{t("sources.recentRuns")}</CardTitle>
            {data.recent_runs.length === 0 ? (
              <p className="text-muted-foreground">{t("sources.runsEmpty")}</p>
            ) : (
              <div className="surface overflow-auto rounded-card">
                <table aria-label={t("sources.recentRuns")} className="w-full text-sm">
                  <thead>
                    <tr className="text-start text-xs tracking-wide text-muted-foreground uppercase">
                      {(
                        [
                          "sources.columnTime",
                          "sources.columnSource",
                          "sources.columnCompany",
                          "sources.columnStatus",
                          "sources.columnHttp",
                          "sources.columnNew",
                          ...(showDuration ? (["sources.columnDuration"] as const) : []),
                          "sources.columnError",
                        ] as const
                      ).map((key) => (
                        <th key={key} className="border-b px-3 py-2.5 text-start font-medium">
                          {t(key)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {shownRuns.map((run) => (
                      <tr key={run.id} data-testid="run-row" className="border-b last:border-0">
                        <td className="px-3 py-2 whitespace-nowrap">
                          {formatRelative(run.started_at, new Date())}
                        </td>
                        <td className="px-3 py-2">{tValue("sourceName", run.source)}</td>
                        <td dir="auto" className="max-w-48 truncate px-3 py-2">
                          {run.company_name ?? t("common.none")}
                        </td>
                        <td className="px-3 py-2">
                          <Badge className={statusClass(run.status)}>
                            {statusLabel(run.status)}
                          </Badge>
                        </td>
                        <td className="px-3 py-2 tabular-nums">
                          {run.http_status ?? t("common.none")}
                        </td>
                        <td className="px-3 py-2 tabular-nums">{run.items_new}</td>
                        {showDuration && (
                          <td className="px-3 py-2 whitespace-nowrap tabular-nums">
                            {run.duration_ms === null
                              ? t("common.none")
                              : t("sources.millis", { ms: run.duration_ms })}
                          </td>
                        )}
                        <td
                          dir="auto"
                          className="max-w-64 truncate px-3 py-2 text-destructive"
                          title={run.error ?? undefined}
                        >
                          {run.error}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {allRuns.length > TABLE_ROWS && (
              <Button
                variant="ghost"
                size="sm"
                className="self-start"
                aria-expanded={showAll}
                onClick={() => setShowAll((value) => !value)}
              >
                {showAll ? t("sources.showLess") : t("sources.showAll", { count: allRuns.length })}
              </Button>
            )}
          </section>
        </>
      )}
    </>
  );
}
