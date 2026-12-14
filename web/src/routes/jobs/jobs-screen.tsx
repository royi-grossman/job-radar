import { useNavigate, useSearch } from "@tanstack/react-router";
import { useCallback, useMemo } from "react";
import { useJobsList } from "../../api/queries";
import type { JobRow, Tab } from "../../api/types";
import { ErrorBanner } from "../../components/error-banner";
import { PageHeader } from "../../components/page-header";
import { PostingDrawer } from "../../components/posting-drawer";
import { Skeleton } from "../../components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/tabs";
import { useDrawer } from "../../components/use-drawer";
import { VirtualTable } from "../../components/virtual-table";
import { t } from "../../strings/t";
import { type JobsSearch, parseJobsSearch, TABS, toJobsQuery } from "../search";
import { jobColumns } from "./columns";
import { Filters } from "./filters";

const TAB_KEYS = {
  for_me: "jobs.tabForMe",
  watchlist: "jobs.tabWatchlist",
  all: "jobs.tabAll",
} as const;

const rowId = (row: JobRow) => row.id;

export function JobsScreen() {
  const search = parseJobsSearch(useSearch({ from: "/jobs" }) as Record<string, unknown>);
  const navigate = useNavigate();
  const tab = search.tab ?? "for_me";
  const query = toJobsQuery(search);
  const list = useJobsList(query);
  const rows = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);

  const change = (changes: Partial<JobsSearch>, replace = false) => {
    const next: Record<string, unknown> = { ...search, ...changes };
    void navigate({ to: "/jobs", search: parseJobsSearch(next), replace });
  };
  const posting = search.posting;
  const setPosting = useCallback(
    (id: number | undefined, replace: boolean) => {
      void navigate({
        to: "/jobs",
        search: (previous) =>
          parseJobsSearch({ ...(previous as Record<string, unknown>), posting: id }),
        replace,
      });
    },
    [navigate],
  );
  const drawer = useDrawer(posting, setPosting);
  const columns = jobColumns(search, tab === "watchlist", change);
  const { fetchNextPage } = list;
  const loadMore = useCallback(() => void fetchNextPage({ cancelRefetch: false }), [fetchNextPage]);
  const companyName =
    search.company === undefined
      ? ""
      : (rows.find((row) => row.company?.id === search.company)?.company?.name ??
        String(search.company));

  return (
    <>
      <PageHeader title={t("jobs.title")} />
      <Tabs
        value={tab}
        onValueChange={(value) => change({ tab: value === "for_me" ? undefined : (value as Tab) })}
        className="flex min-h-0 flex-1 flex-col gap-3"
      >
        <TabsList className="self-start">
          {TABS.map((value) => (
            <TabsTrigger key={value} value={value}>
              {t(TAB_KEYS[value])}
            </TabsTrigger>
          ))}
        </TabsList>
        <Filters search={search} companyName={companyName} onChange={change} />
        <ErrorBanner error={list.error} onRetry={() => void list.refetch()} />
        <TabsContent value={tab} className="flex min-h-80 flex-1 flex-col">
          {list.isPending ? (
            <Skeleton className="h-64" />
          ) : (
            <>
              <VirtualTable
                key={JSON.stringify(query)}
                label={t("jobs.title")}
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
              {rows.length === 0 && !list.isError && (
                <p className="text-muted-foreground">{t("jobs.empty")}</p>
              )}
            </>
          )}
        </TabsContent>
      </Tabs>
      <PostingDrawer
        postingId={posting}
        asOf={list.data?.pages[0]?.as_of}
        ready={!list.isPending}
        onClose={drawer.close}
        onSelect={drawer.replace}
      />
    </>
  );
}
