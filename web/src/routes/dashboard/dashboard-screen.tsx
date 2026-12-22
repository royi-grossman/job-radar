import { useNavigate, useSearch } from "@tanstack/react-router";
import { Briefcase, Building2, CircleCheck, Plug, Sparkles } from "lucide-react";
import { useCallback } from "react";
import { useDashboard } from "../../api/queries";
import { ErrorBanner } from "../../components/error-banner";
import { PageHeader } from "../../components/page-header";
import { PostingDrawer } from "../../components/posting-drawer";
import { Reveal } from "../../components/reveal";
import { Skeleton } from "../../components/ui/skeleton";
import { useDrawer } from "../../components/use-drawer";
import { t } from "../../strings/t";
import { parseDashboardSearch } from "../search";
import { DashboardCharts, TopCompanies } from "./charts";
import { CountCard } from "./count-card";
import { LiveFeed } from "./live-feed";
import { useFeedSeed } from "./use-feed-seed";

const CARDS = [
  ["new_this_week", "dashboard.newThisWeek", Sparkles],
  ["fit_open", "dashboard.fitOpen", CircleCheck],
  ["open_israel_postings", "dashboard.openPostings", Briefcase],
  ["approved_boards", "dashboard.approvedBoards", Plug],
  ["companies", "dashboard.companies", Building2],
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
      <PageHeader title={t("dashboard.title")} />
      <ErrorBanner error={counts.error ?? seed.error} onRetry={retry} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {data !== undefined
          ? CARDS.map(([field, key, icon]) => (
              <Reveal key={field} index={CARDS.findIndex(([name]) => name === field)}>
                <CountCard
                  field={field}
                  label={t(key)}
                  value={data[field]}
                  icon={icon}
                  zeroHint={
                    field === "new_this_week" || field === "fit_open"
                      ? t("dashboard.noneYet")
                      : undefined
                  }
                />
              </Reveal>
            ))
          : counts.isPending && CARDS.map(([field]) => <Skeleton key={field} className="h-20" />)}
      </div>
      <DashboardCharts />
      <div className="grid grid-cols-12 items-start gap-4">
        <div className="col-span-8">
          <LiveFeed loading={seed.isPending} onOpen={drawer.open} />
        </div>
        <div className="col-span-4">
          <TopCompanies />
        </div>
      </div>
      <PostingDrawer postingId={posting} onClose={drawer.close} onSelect={drawer.replace} />
    </>
  );
}
