import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { Star } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useCompanyWatch } from "../../api/mutations";
import { useCompaniesList, useCompaniesSummary } from "../../api/queries";
import type { CompanyRow } from "../../api/types";
import { CompanyLogo } from "../../components/company-logo";
import { ErrorBanner } from "../../components/error-banner";
import { PageHeader } from "../../components/page-header";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Checkbox } from "../../components/ui/checkbox";
import { Input } from "../../components/ui/input";
import { Skeleton } from "../../components/ui/skeleton";
import { type Column, VirtualTable } from "../../components/virtual-table";
import { t, tValue } from "../../strings/t";
import { CheckGroup } from "../jobs/filters";
import {
  ATS_VALUES,
  type CompaniesSearch,
  parseCompaniesSearch,
  toCompaniesQuery,
} from "../search";
import { CoverageBar } from "./coverage-bar";

const SEARCH_DELAY_MS = 250;
const rowId = (row: CompanyRow) => row.id;

export function CompaniesScreen() {
  const search = parseCompaniesSearch(useSearch({ from: "/companies" }) as Record<string, unknown>);
  const navigate = useNavigate();
  const query = toCompaniesQuery(search);
  const list = useCompaniesList(query);
  const rows = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const watch = useCompanyWatch();
  const summary = useCompaniesSummary();

  const change = (changes: Partial<CompaniesSearch>) => {
    const next: Record<string, unknown> = { ...search, ...changes };
    void navigate({ to: "/companies", search: parseCompaniesSearch(next) });
  };

  const [text, setText] = useState(search.q ?? "");
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // Back and Forward change the URL under the box.
  useEffect(() => setText(search.q ?? ""), [search.q]);
  useEffect(() => () => clearTimeout(timer.current), []);
  const type = (value: string) => {
    setText(value);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      void navigate({
        to: "/companies",
        search: (previous) =>
          parseCompaniesSearch({ ...(previous as Record<string, unknown>), q: value }),
        replace: true,
      });
    }, SEARCH_DELAY_MS);
  };

  const columns: Column<CompanyRow>[] = [
    {
      id: "watch",
      header: t("companies.columnWatch"),
      cell: (row) => (
        <Button
          variant="ghost"
          size="icon"
          aria-pressed={row.watched}
          aria-label={t(row.watched ? "companies.unwatch" : "companies.watch", { name: row.name })}
          onClick={() => watch.mutate({ id: row.id, watched: !row.watched, name: row.name })}
        >
          <Star
            aria-hidden="true"
            className={row.watched ? "size-4 fill-primary text-primary" : "size-4"}
          />
        </Button>
      ),
    },
    {
      id: "name",
      header: t("companies.columnName"),
      cell: (row) => (
        <Link
          to="/companies/$id"
          params={{ id: String(row.id) }}
          className="flex items-center gap-2.5 font-medium hover:text-primary"
        >
          <CompanyLogo id={row.id} name={row.name} hasLogo={row.has_logo} />
          <span data-testid="company-name" dir="auto" className="truncate">
            {row.name}
          </span>
        </Link>
      ),
    },
    {
      id: "name_he",
      header: t("companies.columnNameHe"),
      cell: (row) => (
        <span data-testid="company-name-he" dir="auto">
          {row.name_he}
        </span>
      ),
    },
    {
      id: "category",
      header: t("companies.columnCategory"),
      cell: (row) =>
        row.category ? (
          <Badge dir="auto" className="bg-muted/60">
            {row.category}
          </Badge>
        ) : (
          t("common.none")
        ),
    },
    {
      id: "size",
      header: t("companies.columnSize"),
      cell: (row) => (
        <span className="tabular-nums">
          {row.size ? tValue("companySize", row.size) : t("common.none")}
        </span>
      ),
    },
    {
      id: "domain",
      header: t("companies.columnDomain"),
      cell: (row) => <span className="text-muted-foreground">{row.domain}</span>,
    },
    {
      id: "boards",
      header: t("companies.columnBoards"),
      cell: (row) => (
        <span className={row.boards > 0 ? "tabular-nums" : "tabular-nums text-muted-foreground/60"}>
          {row.boards}
        </span>
      ),
    },
    {
      id: "postings",
      header: t("companies.columnPostings"),
      sorted: "descending",
      cell: (row) =>
        row.open_israel_postings > 0 ? (
          <Link
            to="/jobs"
            search={{ tab: "all", company: row.id }}
            aria-label={t("companies.openJobs", { name: row.name })}
            className="inline-flex min-w-8 justify-center rounded-md bg-accent px-2 py-0.5 tabular-nums hover:text-primary"
          >
            {row.open_israel_postings}
          </Link>
        ) : (
          <span className="tabular-nums text-muted-foreground/60">0</span>
        ),
    },
  ];

  const { fetchNextPage } = list;
  const loadMore = useCallback(() => void fetchNextPage({ cancelRefetch: false }), [fetchNextPage]);

  return (
    <>
      <PageHeader
        title={t("companies.title")}
        subtitle={
          summary.data &&
          t(
            summary.data.changed_last_7_days > 0
              ? "companies.coverageSummary"
              : "companies.coverageTotal",
            {
              count: summary.data.total.toLocaleString("en-US"),
              changed: summary.data.changed_last_7_days,
            },
          )
        }
      />
      {summary.data && (
        <CoverageBar
          summary={summary.data}
          boardSelected={search.has_boards ?? false}
          onToggleBoard={() => change({ has_boards: search.has_boards ? undefined : true })}
        />
      )}
      <div className="surface flex flex-wrap items-center gap-x-6 gap-y-2.5 rounded-xl px-4 py-3 text-sm">
        <Input
          type="search"
          aria-label={t("companies.search")}
          placeholder={t("companies.search")}
          dir="auto"
          value={text}
          onChange={(event) => type(event.target.value)}
        />
        <label className="flex items-center gap-1.5">
          <Checkbox
            checked={search.watched ?? false}
            onChange={(event) => change({ watched: event.target.checked || undefined })}
          />
          {t("companies.watched")}
        </label>
        <label className="flex items-center gap-1.5">
          <Checkbox
            checked={search.has_boards ?? false}
            onChange={(event) => change({ has_boards: event.target.checked || undefined })}
          />
          {t("companies.hasBoards")}
        </label>
        {summary.data && summary.data.sizes.length > 0 && (
          <CheckGroup
            legend={t("companies.size")}
            values={summary.data.sizes.map((item) => item.value)}
            selected={search.size}
            label={(value) => tValue("companySize", value)}
            onChange={(size) => change({ size })}
          />
        )}
        {summary.data && summary.data.categories.length > 0 && (
          <details>
            <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
              {t("companies.category")}
            </summary>
            <CheckGroup
              hideLegend
              legend={t("companies.category")}
              values={summary.data.categories.map((item) => item.value)}
              selected={search.category}
              label={(value) => value}
              onChange={(category) => change({ category })}
            />
          </details>
        )}
        <CheckGroup
          legend={t("companies.hiringSystem")}
          values={ATS_VALUES}
          selected={search.ats}
          label={(value) => tValue("ats", value)}
          onChange={(ats) => change({ ats })}
        />
      </div>
      <ErrorBanner error={list.error} onRetry={() => void list.refetch()} />
      <div className="flex min-h-80 flex-1 flex-col">
        {list.isPending ? (
          <Skeleton className="h-64" />
        ) : (
          <>
            <VirtualTable
              key={JSON.stringify(query)}
              label={t("companies.title")}
              columns={columns}
              rows={rows}
              rowId={rowId}
              rowTestId="company-row"
              idAttribute="data-company-id"
              hasNextPage={list.hasNextPage}
              fetching={list.isFetching}
              failed={list.isError}
              fetchNextPage={loadMore}
            />
            {rows.length === 0 && !list.isError && (
              <p className="text-muted-foreground">{t("companies.empty")}</p>
            )}
          </>
        )}
      </div>
    </>
  );
}
