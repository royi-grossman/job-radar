import { Activity, AlertTriangle, CircleCheck, CircleDashed } from "lucide-react";
import { useSources } from "../../api/queries";
import type { RunOut, SourceOut } from "../../api/types";
import { Card, CardTitle } from "../../components/card";
import { CountUp } from "../../components/count-up";
import { ErrorBanner } from "../../components/error-banner";
import { PageHeader } from "../../components/page-header";
import { Reveal } from "../../components/reveal";
import { Badge } from "../../components/ui/badge";
import { Skeleton } from "../../components/ui/skeleton";
import { formatDateTime, formatRelative } from "../../lib/format";
import { t, tValue } from "../../strings/t";

const OK_STATUSES: ReadonlySet<string> = new Set(["ok", "success", "succeeded"]);
const STRIP_LENGTH = 30;

type Health = "healthy" | "failing" | "idle";

function healthOf(source: SourceOut): Health {
  if (source.runs === 0 && source.last_run_at === null) {
    return "idle";
  }
  const failing =
    source.last_error !== null &&
    (source.last_ok_at === null ||
      (source.last_run_at !== null &&
        Date.parse(source.last_run_at) > Date.parse(source.last_ok_at)));
  return failing ? "failing" : "healthy";
}

const HEALTH = {
  healthy: { icon: CircleCheck, className: "border-good text-good", key: "sources.healthy" },
  failing: {
    icon: AlertTriangle,
    className: "border-destructive text-destructive",
    key: "sources.failing",
  },
  idle: { icon: CircleDashed, className: "text-muted-foreground", key: "sources.idle" },
} as const;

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
            title={`${formatDateTime(run.started_at)}: ${run.status}`}
            className={
              OK_STATUSES.has(run.status)
                ? "h-5 w-1.5 rounded-full bg-good"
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

function SourceCard({ source, runs }: { source: SourceOut; runs: readonly RunOut[] }) {
  const name = tValue("sourceName", source.key);
  const now = new Date();
  return (
    <Card data-testid="source-card" data-source={source.key} className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Activity aria-hidden="true" className="size-4 text-primary" />
          {name}
        </h2>
        <HealthBadge health={healthOf(source)} />
      </div>
      <dl className="grid grid-cols-3 gap-4">
        <Counter label={t("sources.openPostings")} value={source.postings_open} />
        <Counter label={t("sources.inIsrael")} value={source.postings_israel} />
        <Counter label={t("sources.newItems")} value={source.items_new} />
        <Counter label={t("sources.runs")} value={source.runs} />
        <Counter label={t("sources.failures")} value={source.failures} />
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
      {runs.length > 0 && <RunStrip name={name} runs={runs} />}
      <p className="text-sm text-muted-foreground">
        {t("sources.lastRun")}:{" "}
        {source.last_run_at ? formatRelative(source.last_run_at, now) : t("common.never")}
        {source.last_ok_at && (
          <>
            {" · "}
            {t("sources.lastOk")}: {formatRelative(source.last_ok_at, now)}
          </>
        )}
      </p>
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
  const data = sources.data;
  return (
    <>
      <PageHeader title={t("sources.title")} subtitle={t("sources.subtitle")} />
      <ErrorBanner error={sources.error} onRetry={() => void sources.refetch()} />
      {sources.isPending && (
        <div className="grid grid-cols-3 gap-4">
          {[0, 1, 2].map((key) => (
            <Skeleton key={key} className="h-64" />
          ))}
        </div>
      )}
      {data && (
        <>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {data.sources.map((source, index) => (
              <Reveal key={source.key} index={index}>
                <SourceCard
                  source={source}
                  runs={data.recent_runs.filter((run) => run.source === source.key)}
                />
              </Reveal>
            ))}
          </div>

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
                          "sources.columnDuration",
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
                    {data.recent_runs.map((run) => (
                      <tr key={run.id} data-testid="run-row" className="border-b last:border-0">
                        <td className="px-3 py-2 whitespace-nowrap">
                          {formatRelative(run.started_at, new Date())}
                        </td>
                        <td className="px-3 py-2">{tValue("sourceName", run.source)}</td>
                        <td dir="auto" className="max-w-48 truncate px-3 py-2">
                          {run.company_name ?? t("common.none")}
                        </td>
                        <td className="px-3 py-2">
                          <Badge
                            className={
                              OK_STATUSES.has(run.status)
                                ? "border-good text-good"
                                : "border-destructive text-destructive"
                            }
                          >
                            {run.status}
                          </Badge>
                        </td>
                        <td className="px-3 py-2 tabular-nums">
                          {run.http_status ?? t("common.none")}
                        </td>
                        <td className="px-3 py-2 tabular-nums">{run.items_new}</td>
                        <td className="px-3 py-2 whitespace-nowrap tabular-nums">
                          {run.duration_ms === null
                            ? t("common.none")
                            : t("sources.millis", { ms: run.duration_ms })}
                        </td>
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
          </section>

          <section className="flex flex-col gap-3">
            <CardTitle>{t("sources.events")}</CardTitle>
            {data.events.length === 0 ? (
              <p className="text-muted-foreground">{t("sources.eventsEmpty")}</p>
            ) : (
              <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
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
        </>
      )}
    </>
  );
}
