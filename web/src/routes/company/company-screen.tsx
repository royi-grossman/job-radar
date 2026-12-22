import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { ArrowLeft, Building2, ExternalLink, Star } from "lucide-react";
import { type ReactNode, useCallback, useMemo, useState } from "react";
import { useCompanyWatch } from "../../api/mutations";
import { useCompany, useJobsList } from "../../api/queries";
import type { CompanyDetail, JobRow } from "../../api/types";
import { CompanyLogo } from "../../components/company-logo";
import { ErrorBanner } from "../../components/error-banner";
import { PostingDrawer } from "../../components/posting-drawer";
import { Reveal } from "../../components/reveal";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Skeleton } from "../../components/ui/skeleton";
import { useDrawer } from "../../components/use-drawer";
import { VirtualTable } from "../../components/virtual-table";
import { formatDateTime, formatRelative } from "../../lib/format";
import { isWebUrl } from "../../lib/url";
import { t, tValue } from "../../strings/t";
import { jobColumns, type SortState } from "../jobs/columns";
import { parseCompanySearch, parseId } from "../search";

const rowId = (row: JobRow) => row.id;

export function CompanyScreen() {
  const params = useParams({ from: "/companies/$id" });
  const id = parseId(params.id);
  const company = useCompany(id);
  const notFound = id === undefined || company.error?.status === 404;
  if (notFound) {
    return <NotFound />;
  }
  if (company.data === undefined) {
    return (
      <>
        <BackLink />
        <ErrorBanner error={company.error} onRetry={() => void company.refetch()} />
        {!company.isError && <Skeleton className="h-40" />}
      </>
    );
  }
  return <Company company={company.data} />;
}

function BackLink() {
  return (
    <Link
      to="/companies"
      className="inline-flex items-center gap-1.5 self-start text-sm text-muted-foreground hover:text-foreground"
    >
      <ArrowLeft aria-hidden="true" className="size-4 rtl:rotate-180" />
      {t("company.all")}
    </Link>
  );
}

function NotFound() {
  return (
    <>
      <BackLink />
      <div className="surface mx-auto mt-16 flex max-w-md flex-col items-center gap-3 rounded-card p-10 text-center">
        <Building2 aria-hidden="true" className="size-10 text-muted-foreground" />
        <h1 className="text-xl font-semibold">{t("company.notFound")}</h1>
        <p className="text-muted-foreground">{t("company.notFoundHint")}</p>
      </div>
    </>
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

function Company({ company }: { company: CompanyDetail }) {
  const navigate = useNavigate();
  const watch = useCompanyWatch();
  const { posting } = parseCompanySearch(
    useSearch({ from: "/companies/$id" }) as Record<string, unknown>,
  );
  const [sort, setSort] = useState<SortState>({});
  const list = useJobsList({ tab: "all", company_id: company.id, ...sort });
  const rows = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const columns = useMemo(
    () => jobColumns(sort, false, setSort).filter((column) => column.id !== "company"),
    [sort],
  );
  const setPosting = useCallback(
    (next: number | undefined, replace: boolean) => {
      void navigate({
        to: "/companies/$id",
        params: { id: String(company.id) },
        search: next === undefined ? {} : { posting: next },
        replace,
      });
    },
    [navigate, company.id],
  );
  const drawer = useDrawer(posting, setPosting);
  const { fetchNextPage } = list;
  const loadMore = useCallback(() => void fetchNextPage({ cancelRefetch: false }), [fetchNextPage]);
  const website = company.domain ? `https://${company.domain}` : null;

  return (
    <>
      <BackLink />
      <Reveal>
        <header className="surface flex flex-wrap items-center gap-5 rounded-card p-6">
          <CompanyLogo id={company.id} name={company.name} hasLogo={company.has_logo} size="xl" />
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <div className="flex flex-wrap items-center gap-3">
              <h1 data-testid="company-title" dir="auto" className="text-2xl font-semibold">
                {company.name}
              </h1>
              <Button
                variant="ghost"
                size="icon"
                aria-pressed={company.watched}
                aria-label={t(company.watched ? "companies.unwatch" : "companies.watch", {
                  name: company.name,
                })}
                onClick={() =>
                  watch.mutate({ id: company.id, watched: !company.watched, name: company.name })
                }
              >
                <Star
                  aria-hidden="true"
                  className={company.watched ? "size-5 fill-primary text-primary" : "size-5"}
                />
              </Button>
            </div>
            {company.name_he && (
              <p dir="auto" className="text-muted-foreground">
                {company.name_he}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              {company.category && (
                <Badge dir="auto" className="bg-muted/60">
                  {company.category}
                </Badge>
              )}
              {company.size && (
                <Badge className="bg-muted/60 tabular-nums">
                  {tValue("companySize", company.size)}
                </Badge>
              )}
              {website && isWebUrl(website) && (
                <a
                  href={website}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-sm text-primary hover:underline"
                >
                  {t("company.website")}
                  <ExternalLink aria-hidden="true" className="size-3.5" />
                </a>
              )}
              {isWebUrl(company.careers_url) && (
                <a
                  href={company.careers_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-sm text-primary hover:underline"
                >
                  {t("company.careers")}
                  <ExternalLink aria-hidden="true" className="size-3.5" />
                </a>
              )}
            </div>
          </div>
          <dl className="grid grid-cols-2 gap-x-8 gap-y-3 sm:grid-cols-4">
            <Fact label={t("company.postings")}>
              <span className="text-lg font-semibold tabular-nums">
                {company.open_israel_postings}
              </span>
            </Fact>
            <Fact label={t("company.boards")}>
              <span className="text-lg font-semibold tabular-nums">{company.boards.length}</span>
            </Fact>
            <Fact label={t("company.firstSeen")}>
              {formatRelative(company.first_seen_at, new Date())}
            </Fact>
            <Fact label={t("company.updated")}>
              {formatRelative(company.updated_at, new Date())}
            </Fact>
            {company.legal_name_he && (
              <Fact label={t("company.legalName")}>{company.legal_name_he}</Fact>
            )}
            {company.company_number && (
              <Fact label={t("company.number")}>{company.company_number}</Fact>
            )}
          </dl>
        </header>
      </Reveal>

      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium tracking-wide text-muted-foreground">
          {t("company.openRoles")}
        </h2>
        <ErrorBanner error={list.error} onRetry={() => void list.refetch()} />
        {list.isPending ? (
          <Skeleton className="h-40" />
        ) : rows.length === 0 ? (
          <p className="text-muted-foreground">{t("company.noPostings")}</p>
        ) : (
          <div className="flex max-h-[28rem] min-h-40 flex-col">
            <VirtualTable
              key={JSON.stringify(sort)}
              label={t("company.openRoles")}
              columns={columns}
              rows={rows}
              rowId={rowId}
              rowTestId="job-row"
              idAttribute="data-posting-id"
              onOpen={drawer.open}
              hasNextPage={list.hasNextPage}
              fetching={list.isFetching}
              failed={list.isError}
              fetchNextPage={loadMore}
            />
          </div>
        )}
      </section>

      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium tracking-wide text-muted-foreground">
          {t("company.boards")}
        </h2>
        {company.boards.length === 0 ? (
          <p className="text-muted-foreground">{t("company.noBoards")}</p>
        ) : (
          <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {company.boards.map((board) => (
              <li key={board.id} data-testid="board-card" className="surface rounded-card p-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">{tValue("ats", board.ats)}</span>
                  <Badge
                    className={
                      board.status === "approved"
                        ? "border-good text-good"
                        : "text-muted-foreground"
                    }
                  >
                    {tValue("boardStatus", board.status)}
                  </Badge>
                </div>
                <dl className="mt-3 grid grid-cols-2 gap-2 text-sm">
                  <Fact label={t("company.tier")}>{board.tier}</Fact>
                  <Fact label={t("company.foundBy")}>{board.found_by}</Fact>
                  <Fact label={t("company.match")}>
                    {board.match_score === null ? t("common.none") : Math.round(board.match_score)}
                  </Fact>
                  <Fact label={t("company.lastPolled")}>
                    {board.last_polled_at
                      ? formatRelative(board.last_polled_at, new Date())
                      : t("common.never")}
                  </Fact>
                </dl>
                {board.last_error && (
                  <p dir="auto" className="mt-3 truncate text-sm text-destructive">
                    {board.last_error}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {company.changes.length > 0 && (
        <section data-testid="change-timeline" className="flex flex-col gap-3">
          <h2 className="text-sm font-medium tracking-wide text-muted-foreground">
            {t("company.changes")}
          </h2>
          <ol className="surface flex flex-col gap-4 rounded-card p-5">
            {company.changes.map((change) => (
              <li
                key={`${change.at}:${change.field}`}
                className="relative flex flex-col gap-0.5 border-s ps-4 before:absolute before:-start-[5px] before:top-1.5 before:size-2 before:rounded-full before:bg-brand"
              >
                <span className="text-xs text-muted-foreground">
                  {formatDateTime(change.at)} · {change.source}
                </span>
                <span dir="auto" className="text-sm">
                  <span className="font-medium">{change.field}</span>{" "}
                  <bdi>{change.new_value ?? t("common.none")}</bdi>
                  {change.old_value !== null && (
                    <span className="text-muted-foreground">
                      {" "}
                      ({t("company.changeFrom")} <bdi>{change.old_value}</bdi>)
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ol>
        </section>
      )}
      <PostingDrawer postingId={posting} onClose={drawer.close} onSelect={drawer.replace} />
    </>
  );
}
