import { Link, useNavigate } from "@tanstack/react-router";
import { useDashboardCharts } from "../../api/queries";
import type { RoleFamily } from "../../api/types";
import { Card, CardTitle } from "../../components/card";
import { AreaChart } from "../../components/charts/area-chart";
import { BarList } from "../../components/charts/bar-list";
import { Funnel } from "../../components/charts/funnel";
import { CompanyLogo } from "../../components/company-logo";
import { ErrorBanner } from "../../components/error-banner";
import { Reveal } from "../../components/reveal";
import { Skeleton } from "../../components/ui/skeleton";
import { formatDay } from "../../lib/format";
import { t, tValue } from "../../strings/t";
import { ROLE_FAMILIES } from "../search";

const ROLE_ROWS = 5;
/** Families that are not software work; they stay out of the tech funnel and the family bars. */
const NOT_SOFTWARE: ReadonlySet<string> = new Set([
  "other",
  "generic",
  "product",
  "design",
  "unknown",
]);
const NOT_SHOWN: ReadonlySet<string> = new Set(["other", "generic", "unknown"]);
const MATCH_VERDICTS: ReadonlySet<string> = new Set(["fit", "unknown"]);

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
    .filter((item) => item.count > 0 && !NOT_SHOWN.has(item.value))
    .slice(0, ROLE_ROWS)
    .map((item) => ({
      key: item.value,
      label: tValue("roleFamily", item.value),
      value: item.count,
    }));
  const openInIsrael = data.role_family.reduce((sum, item) => sum + item.count, 0);
  const softwareRoles = data.role_family
    .filter((item) => !NOT_SOFTWARE.has(item.value))
    .reduce((sum, item) => sum + item.count, 0);
  const matches = data.verdict
    .filter((item) => MATCH_VERDICTS.has(item.value))
    .reduce((sum, item) => sum + item.count, 0);
  const stages = [
    { key: "open", label: t("dashboard.funnelOpen"), value: openInIsrael },
    { key: "software", label: t("dashboard.funnelSoftware"), value: softwareRoles },
    { key: "matches", label: t("dashboard.funnelMatches"), value: matches },
  ];

  return (
    <div className="grid grid-cols-12 gap-4">
      <Reveal index={5} className="col-span-6 h-60">
        <Card className="flex h-full flex-col p-4">
          <CardTitle>{t("dashboard.firstSeen")}</CardTitle>
          <div className="mt-1 min-h-0 flex-1">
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
      <Reveal index={6} className="col-span-3 h-60">
        <Card className="h-full p-4">
          <CardTitle>{t("dashboard.roleFamilies")}</CardTitle>
          <div className="mt-2.5">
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
      <Reveal index={7} className="col-span-3 h-60">
        <Card className="h-full p-4">
          <CardTitle>{t("dashboard.funnel")}</CardTitle>
          <div className="mt-4">
            <Funnel stages={stages} label={t("dashboard.funnel")} />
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
    <Card className="flex flex-col gap-2 p-4">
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
