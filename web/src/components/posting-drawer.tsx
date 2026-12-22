import { Link } from "@tanstack/react-router";
import { useMemo } from "react";
import { useJobWatch } from "../api/mutations";
import { useJob } from "../api/queries";
import type { JobDrawer } from "../api/types";
import { formatDateTime } from "../lib/format";
import { buildMarks, splitSegments } from "../lib/text";
import { isWebUrl } from "../lib/url";
import { t, tValue } from "../strings/t";
import { AbroadBadge } from "./abroad-badge";
import { AtsBadge } from "./ats-badge";
import { CompanyLogo } from "./company-logo";
import { ErrorBanner } from "./error-banner";
import { ModelInsights, modelName, SimilarRoles } from "./insights";
import { HighlightedText, PostingBody } from "./posting-body";
import { ScoreBar, ScoreRing } from "./score-ring";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Sheet, SheetContent, SheetTitle } from "./ui/sheet";
import { Skeleton } from "./ui/skeleton";
import { VerdictChip } from "./verdict-chip";

export interface PostingDrawerProps {
  /** The sheet is open while this is set. */
  postingId: number | undefined;
  /** The list's `as_of`, so the score matches its row. */
  asOf?: string;
  /** False while the list that supplies `asOf` is still loading. Defaults to true. */
  ready?: boolean;
  /** Escape or the close button. */
  onClose: () => void;
  /** Shows a similar posting in the same drawer. */
  onSelect?: (postingId: number) => void;
}

export function PostingDrawer({
  postingId,
  asOf,
  ready = true,
  onClose,
  onSelect,
}: PostingDrawerProps) {
  const job = useJob(postingId, asOf, ready);
  const notFound = job.error?.status === 404;
  return (
    <Sheet
      open={postingId !== undefined}
      onOpenChange={(open) => {
        if (!open) {
          onClose();
        }
      }}
    >
      <SheetContent
        data-testid="posting-drawer"
        aria-describedby={undefined}
        closeLabel={t("common.close")}
      >
        {job.data !== undefined && !notFound ? (
          <Posting job={job.data} onSelect={onSelect} />
        ) : (
          <>
            <SheetTitle className="text-lg font-semibold">
              {notFound ? t("drawer.notFound") : t("drawer.loading")}
            </SheetTitle>
            {!notFound && <ErrorBanner error={job.error} onRetry={() => void job.refetch()} />}
            {!job.isError && <Skeleton className="h-40" />}
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

const LINK = "rounded-lg border bg-card/60 px-3 py-1.5 text-sm hover:bg-accent";

function Posting({ job, onSelect }: { job: JobDrawer; onSelect?: (postingId: number) => void }) {
  const watch = useJobWatch();
  const { title, body } = job.text;
  const titleSegments = useMemo(
    () => splitSegments(title, buildMarks(title, "title", job.evidence)),
    [title, job.evidence],
  );
  const scored = job.score_breakdown.factors.filter((factor) => factor.points !== 0);
  const unscored = job.score_breakdown.factors.filter((factor) => factor.points === 0);
  const maxPoints = Math.max(1, ...scored.map((factor) => factor.points));
  const bodyMarks = useMemo(() => buildMarks(body, "body", job.evidence), [body, job.evidence]);

  return (
    <>
      <header className="flex flex-col gap-2">
        <SheetTitle data-testid="drawer-title" dir="auto" className="text-xl font-semibold">
          <HighlightedText segments={titleSegments} />
        </SheetTitle>
        <div className="flex items-center gap-3">
          <CompanyLogo id={job.company?.id} name={job.company?.name ?? ""} size="lg" />
          <div className="flex min-w-0 flex-col">
            <p data-testid="drawer-company" dir="auto" className="truncate font-medium">
              {job.company ? (
                <Link
                  to="/companies/$id"
                  params={{ id: String(job.company.id) }}
                  className="hover:text-primary"
                >
                  {job.company.name}
                </Link>
              ) : (
                t("common.none")
              )}
            </p>
            <p data-testid="drawer-location" dir="auto" className="text-sm text-muted-foreground">
              {job.location}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {job.department && (
            <span dir="auto" className="text-sm text-muted-foreground">
              {job.department}
            </span>
          )}
          {job.abroad && <AbroadBadge />}
          <AtsBadge ats={job.ats} />
          {job.closed && <Badge data-testid="closed-chip">{t("jobs.closed")}</Badge>}
        </div>
        <div className="flex flex-wrap gap-2">
          {isWebUrl(job.url) && (
            <a className={LINK} href={job.url} target="_blank" rel="noopener noreferrer">
              {t("drawer.openPosting")}
            </a>
          )}
          {isWebUrl(job.apply_url) && (
            <a className={LINK} href={job.apply_url} target="_blank" rel="noopener noreferrer">
              {t("drawer.apply")}
            </a>
          )}
          <Button
            onClick={() => watch.mutate({ id: job.id, watched: !job.watched, name: job.title })}
          >
            {job.watched ? t("drawer.removeWatch") : t("drawer.addWatch")}
          </Button>
        </div>
      </header>

      <ModelInsights postingId={job.id} />

      <section className="flex flex-col gap-2">
        <h3 className="font-semibold">{t("drawer.score")}</h3>
        <div className="surface flex items-center gap-5 rounded-card p-4">
          <ScoreRing value={job.score_breakdown.total} label={t("drawer.score")} />
          <ul className="flex min-w-0 flex-1 flex-col gap-2.5 text-sm">
            {scored.map((factor) => (
              <li key={factor.factor} data-testid="score-factor" className="flex flex-col gap-1">
                <span className="flex items-baseline gap-3">
                  <span className="font-medium">{tValue("factors", factor.factor)}</span>
                  <span className="tabular-nums">{factor.points}</span>
                  <span dir="auto" className="truncate text-muted-foreground">
                    {factor.reason}
                  </span>
                </span>
                <ScoreBar value={factor.points} max={maxPoints} hideValue />
              </li>
            ))}
            {unscored.length > 0 && (
              <li data-testid="unscored-factors" className="text-xs text-muted-foreground">
                {t("drawer.notScored", {
                  factors: unscored.map((factor) => tValue("factors", factor.factor)).join(", "),
                })}
              </li>
            )}
          </ul>
        </div>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-semibold">{t("drawer.classification")}</h3>
        <div>
          <VerdictChip verdict={job.verdict} factsMissing={job.facts_missing} method={job.method} />
        </div>
        {job.facts_missing ? (
          <p className="text-sm text-muted-foreground">{t("drawer.notClassified")}</p>
        ) : (
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <Fact label={t("drawer.method")} value={methodLabel(job.method, job.rules_version)} />
            <Fact
              label={t("drawer.roleFamily")}
              value={job.role_family && tValue("roleFamily", job.role_family)}
            />
            <Fact
              label={t("drawer.seniority")}
              value={job.seniority && tValue("seniority", job.seniority)}
            />
            <Fact label={t("drawer.minYears")} value={job.min_years} />
            <Fact
              label={
                readByModel(job.rules_version)
                  ? t("drawer.promptVersion")
                  : t("drawer.rulesVersion")
              }
              value={
                readByModel(job.rules_version)
                  ? splitModelVersion(job.rules_version).prompt
                  : job.rules_version
              }
            />
            <Fact
              label={t("drawer.classifiedAt")}
              value={job.classified_at && formatDateTime(job.classified_at)}
            />
          </dl>
        )}
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-semibold">{t("drawer.evidence")}</h3>
        {job.evidence.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("drawer.noEvidence")}</p>
        ) : (
          <ul className="flex flex-col gap-1 text-sm">
            {job.evidence.map((item, index) => (
              <li
                // Items can repeat word for word, and the list is never reordered.
                // biome-ignore lint/suspicious/noArrayIndexKey: the position is what tells them apart
                key={index}
                data-testid="evidence-item"
                className="flex gap-3"
              >
                <span className="font-medium">{tValue("facts", item.fact)}</span>
                <span dir="auto">{item.text}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <SimilarRoles postingId={job.id} onSelect={onSelect} />

      <section className="flex flex-col gap-2">
        <h3 className="font-semibold">{t("drawer.text")}</h3>
        <PostingBody body={body} marks={bodyMarks} />
      </section>
    </>
  );
}

/** A model's facts keep the version as `<model>/<prompt version>`; the model id may hold slashes. */
function splitModelVersion(version: string | null): {
  model: string | null;
  prompt: string | null;
} {
  if (version === null) {
    return { model: null, prompt: null };
  }
  const cut = version.lastIndexOf("/");
  return cut < 0
    ? { model: null, prompt: version }
    : { model: version.slice(0, cut), prompt: version.slice(cut + 1) };
}

/** True for a posting a model has read, also when the model could not decide it. */
function readByModel(version: string | null): boolean {
  return splitModelVersion(version).model !== null;
}

function methodLabel(method: string | null, version: string | null): string | null {
  if (method === null) {
    return null;
  }
  if (method !== "llm") {
    return tValue("method", method);
  }
  const { model } = splitModelVersion(version);
  return model === null || model === ""
    ? t("drawer.methodLlmUnnamed")
    : t("drawer.methodLlm", { model: modelName(model) });
}

function Fact({ label, value }: { label: string; value: string | number | null }) {
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd>{value ?? t("common.none")}</dd>
    </>
  );
}
