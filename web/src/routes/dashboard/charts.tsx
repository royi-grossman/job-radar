import { Link, useNavigate } from "@tanstack/react-router";
import { useDashboardCharts } from "../../api/queries";
import type { RoleFamily } from "../../api/types";
import { Card, CardTitle } from "../../components/card";
import { AreaChart } from "../../components/charts/area-chart";
import { BarList } from "../../components/charts/bar-list";
import { Donut } from "../../components/charts/donut";
import { CompanyLogo } from "../../components/company-logo";
import { ErrorBanner } from "../../components/error-banner";
import { Reveal } from "../../components/reveal";
import { Skeleton } from "../../components/ui/skeleton";
import { formatDay } from "../../lib/format";
import { t, tValue } from "../../strings/t";
import { ROLE_FAMILIES } from "../search";

const VERDICT_COLORS: Record<string, string> = {
  fit: "var(--chart-1)",
  unknown: "var(--chart-3)",
  unfit: "var(--chart-5)",
};
const ROLE_ROWS = 6;

/** Every chart of the dashboard, from one request; they share one loading and error state. */
export function DashboardCharts() {
  const charts = useDashboardCharts();
  const navigate = useNavigate();
  const data = charts.data;
  if (data === undefined) {
    return (
      <>
        <ErrorBanner error={charts.error} onRetry={() => void charts.refetch()} />
        {charts.isPending && (
          <div className="grid grid-cols-12 gap-4">
            <Skeleton className="col-span-6 h-60" />
            <Skeleton className="col-span-3 h-60" />
            <Skeleton className="col-span-3 h-60" />
          </div>
        )}
      </>
    );
  }
  const points = data.first_seen.map((day) => ({ label: formatDay(day.date), value: day.count }));
  const roles = data.role_family
    .filter((item) => item.count > 0)
    .slice(0, ROLE_ROWS)
    .map((item) => ({
      key: item.value,
      label: tValue("roleFamily", item.value),
      value: item.count,
    }));
  const verdictTotal = data.verdict.reduce((sum, item) => sum + item.count, 0);
  const slices = data.verdict.map((item) => ({
    key: item.value,
    label: tValue("verdict", item.value),
    value: item.count,
    color: VERDICT_COLORS[item.value] ?? "var(--chart-4)",
  }));

  return (
    <div className="grid grid-cols-12 gap-4">
      <Reveal index={5} className="col-span-6">
        <Card className="h-full">
          <CardTitle>{t("dashboard.firstSeen")}</CardTitle>
          <div className="mt-2">
            <AreaChart
              points={points}
              label={t("dashboard.firstSeenLabel")}
              readout={(point) =>
                t("dashboard.firstSeenReadout", { date: point.label, count: point.value })
              }
            />
          </div>
        </Card>
      </Reveal>
      <Reveal index={6} className="col-span-3">
        <Card className="h-full">
          <CardTitle>{t("dashboard.roleFamilies")}</CardTitle>
          <div className="mt-4">
            {roles.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("dashboard.chartsEmpty")}</p>
            ) : (
              <BarList
                rows={roles}
                label={t("dashboard.roleFamilies")}
                onSelect={(key) => {
                  if (ROLE_FAMILIES.includes(key as RoleFamily)) {
                    void navigate({
                      to: "/jobs",
                      search: { tab: "all", role_family: [key as RoleFamily] },
                    });
                  }
                }}
              />
            )}
          </div>
        </Card>
      </Reveal>
      <Reveal index={7} className="col-span-3">
        <Card className="h-full">
          <CardTitle>{t("dashboard.verdicts")}</CardTitle>
          <div className="mt-4">
            <Donut
              slices={slices}
              stacked
              label={t("dashboard.verdicts")}
              center={
                <span className="flex flex-col leading-tight">
                  <span className="text-2xl font-semibold tabular-nums">{verdictTotal}</span>
                  <span className="text-xs text-muted-foreground">
                    {t("dashboard.verdictTotal")}
                  </span>
                </span>
              }
            />
          </div>
        </Card>
      </Reveal>
    </div>
  );
}

/** The companies with the most open roles, each opening its page. */
export function TopCompanies() {
  const charts = useDashboardCharts();
  const companies = charts.data?.top_companies ?? [];
  if (companies.length === 0) {
    return null;
  }
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle>{t("dashboard.topCompanies")}</CardTitle>
      <ul aria-label={t("dashboard.topCompaniesLabel")} className="flex flex-col gap-1">
        {companies.map((company) => (
          <li key={company.id}>
            <Link
              to="/companies/$id"
              params={{ id: String(company.id) }}
              className="flex items-center gap-3 rounded-lg p-1.5 transition-colors hover:bg-accent"
            >
              <CompanyLogo id={company.id} name={company.name} hasLogo={company.has_logo} />
              <span dir="auto" className="flex-1 truncate text-sm">
                {company.name}
              </span>
              <span className="tabular-nums text-sm text-muted-foreground">{company.count}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}
