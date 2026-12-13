import { useNavigate, useSearch } from "@tanstack/react-router";
import { useCallback } from "react";
import { useDashboard } from "../../api/queries";
import { ErrorBanner } from "../../components/error-banner";
import { PostingDrawer } from "../../components/posting-drawer";
import { Skeleton } from "../../components/ui/skeleton";
import { useDrawer } from "../../components/use-drawer";
import { t } from "../../strings/t";
import { parseDashboardSearch } from "../search";
import { CountCard } from "./count-card";
import { LiveFeed } from "./live-feed";
import { useFeedSeed } from "./use-feed-seed";

const CARDS = [
  ["new_today", "dashboard.newToday"],
  ["fit_today", "dashboard.fitToday"],
  ["open_israel_postings", "dashboard.openPostings"],
  ["approved_boards", "dashboard.approvedBoards"],
  ["companies", "dashboard.companies"],
] as const;

export function DashboardScreen() {
  const { posting } = parseDashboardSearch(useSearch({ from: "/" }) as Record<string, unknown>);
  const navigate = useNavigate();
  const counts = useDashboard();
  const seed = useFeedSeed();
  const retry = () => {
    void counts.refetch();
    void seed.refetch();
  };
  const setPosting = useCallback(
    (id: number | undefined, replace: boolean) => {
      void navigate({ to: "/", search: id === undefined ? {} : { posting: id }, replace });
    },
    [navigate],
  );
  const drawer = useDrawer(posting, setPosting);
  const data = counts.data;

  return (
    <>
      <h1 className="text-2xl font-semibold">{t("dashboard.title")}</h1>
      <ErrorBanner error={counts.error ?? seed.error} onRetry={retry} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {data !== undefined
          ? CARDS.map(([field, key]) => (
              <CountCard key={field} field={field} label={t(key)} value={data[field]} />
            ))
          : counts.isPending && CARDS.map(([field]) => <Skeleton key={field} className="h-20" />)}
      </div>
      <LiveFeed loading={seed.isPending} onOpen={drawer.open} />
      <PostingDrawer postingId={posting} onClose={drawer.close} />
    </>
  );
}
