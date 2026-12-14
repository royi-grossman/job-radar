import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { ApiError } from "../../api/client";
import { useSaveLabel, useSkipLabel } from "../../api/mutations";
import { useLabelProgress, useNextLabel } from "../../api/queries";
import { queryKeys } from "../../api/query-keys";
import type { JobDrawer, LabelBody, LabelProgress } from "../../api/types";
import { CompanyLogo } from "../../components/company-logo";
import { ErrorBanner } from "../../components/error-banner";
import { PageHeader } from "../../components/page-header";
import { PostingBody } from "../../components/posting-body";
import { Button } from "../../components/ui/button";
import { Progress } from "../../components/ui/progress";
import { Skeleton } from "../../components/ui/skeleton";
import { isWebUrl } from "../../lib/url";
import { t } from "../../strings/t";
import { LabelForm } from "./label-form";

const targetMet = (progress: LabelProgress) =>
  progress.labelled >= progress.target && progress.labelled_hebrew >= progress.target_hebrew;

/** The API's own words for a rejected label (422), or a general message. */
function saveMessages(error: ApiError): string[] {
  if (error.status === 422) {
    const { detail } = error;
    if (typeof detail === "string") {
      return [detail];
    }
    if (Array.isArray(detail)) {
      return detail.map((item: { msg?: unknown }) => String(item.msg));
    }
  }
  return [t("errors.saveFailed")];
}

export function LabelScreen() {
  const queryClient = useQueryClient();
  const next = useNextLabel();
  const progress = useLabelProgress();
  const save = useSaveLabel();
  const skip = useSkipLabel();
  const [previous, setPrevious] = useState<{ posting: JobDrawer; label: LabelBody } | null>(null);
  const [correcting, setCorrecting] = useState(false);
  const [reached, setReached] = useState(false);

  const counts = progress.data ?? next.data?.progress;
  const posting = correcting ? previous?.posting : next.data?.posting;
  const failure = save.error ?? skip.error;

  const done = () => setCorrecting(false);
  // One write at a time, and none for a posting that is about to be replaced.
  const busy = save.isPending || skip.isPending || next.isFetching;

  const onSave = (body: LabelBody) => {
    if (posting === undefined) {
      return;
    }
    const before = counts;
    skip.reset();
    save.mutate(
      { postingId: posting.id, body },
      {
        onSuccess: () => {
          // The counts were fetched again before this runs.
          const after = queryClient.getQueryData<LabelProgress>(queryKeys.labelProgress());
          if (before && after && !targetMet(before) && targetMet(after)) {
            setReached(true);
          }
          setPrevious({ posting, label: body });
          done();
        },
      },
    );
  };

  const onSkip = () => {
    save.reset();
    if (correcting) {
      // It has a label already: leaving the correction returns to the queue.
      done();
    } else if (posting !== undefined) {
      skip.mutate(posting.id, { onSuccess: done });
    }
  };

  const onPrevious = () => {
    save.reset();
    skip.reset();
    setCorrecting(true);
  };

  return (
    <>
      <PageHeader title={t("label.title")} />
      <ErrorBanner
        error={next.error ?? progress.error}
        onRetry={() => {
          void next.refetch();
          void progress.refetch();
        }}
      />
      {counts && (
        <div className="surface grid max-w-xl grid-cols-2 gap-6 rounded-card p-4 text-sm">
          <Bar label={t("label.progressLabelled")} value={counts.labelled} max={counts.target} />
          <Bar
            label={t("label.progressHebrew")}
            value={counts.labelled_hebrew}
            max={counts.target_hebrew}
          />
        </div>
      )}
      {reached && (
        <p className="glow rounded-xl border border-primary p-3">{t("label.targetMet")}</p>
      )}
      {failure && (
        <div role="alert" className="rounded-md border border-destructive p-3">
          {saveMessages(failure).map((message) => (
            <p key={message}>{message}</p>
          ))}
        </div>
      )}
      {next.isPending && <Skeleton className="h-64" />}
      {next.data === null && !correcting && (
        <section className="flex flex-col items-start gap-2">
          <h2 className="text-lg font-semibold">{t("label.queueDone")}</h2>
          {counts && (
            <p>
              {t("label.counts", {
                labelled: counts.labelled,
                hebrew: counts.labelled_hebrew,
              })}
            </p>
          )}
          <Button variant="outline" disabled={previous === null || busy} onClick={onPrevious}>
            {t("label.previous")}
          </Button>
        </section>
      )}
      {posting && (
        <div className="grid items-start gap-6 lg:grid-cols-[1fr_22rem]">
          <article
            data-testid="label-posting"
            className="surface flex min-w-0 flex-col gap-2 rounded-card p-6"
          >
            <h2 data-testid="label-title" dir="auto" className="text-xl font-semibold">
              {posting.title}
            </h2>
            <p data-testid="label-company" dir="auto" className="flex items-center gap-2">
              <CompanyLogo id={posting.company?.id} name={posting.company?.name ?? ""} size="sm" />
              {posting.company?.name ?? t("common.none")}
            </p>
            <p data-testid="label-location" dir="auto" className="text-muted-foreground">
              {posting.location}
            </p>
            {posting.department && (
              <p data-testid="label-department" dir="auto" className="text-muted-foreground">
                {posting.department}
              </p>
            )}
            {isWebUrl(posting.url) && (
              <a
                className="self-start underline"
                href={posting.url}
                target="_blank"
                rel="noopener noreferrer"
              >
                {t("label.openPosting")}
              </a>
            )}
            <PostingBody body={posting.text.body} />
          </article>
          <LabelForm
            key={`${posting.id}:${correcting}`}
            initial={correcting ? previous?.label : undefined}
            busy={busy}
            canGoBack={previous !== null && !correcting}
            onSave={onSave}
            onSkip={onSkip}
            onPrevious={onPrevious}
          />
        </div>
      )}
    </>
  );
}

function Bar({ label, value, max }: { label: string; value: number; max: number }) {
  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between">
        <span>{label}</span>
        <span className="tabular-nums">
          {value} / {max}
        </span>
      </div>
      <Progress label={label} value={value} max={max} />
    </div>
  );
}
