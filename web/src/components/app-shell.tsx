import { Link, Outlet } from "@tanstack/react-router";
import {
  Briefcase,
  Building2,
  ClipboardCheck,
  Columns3,
  LayoutDashboard,
  type LucideIcon,
  Radio,
  Settings,
  Tags,
} from "lucide-react";
import { useEffect } from "react";
import { useReviewBoards } from "../api/queries";
import { applyTheme, loadTheme } from "../lib/theme";
import type { LiveStatus } from "../live/controller";
import { useLiveEvents } from "../live/use-live-events";
import type { StringKey } from "../strings/t";
import { t } from "../strings/t";
import { RadarMark } from "./radar-mark";
import { Toaster } from "./ui/sonner";

interface NavLink {
  to: string;
  key: StringKey;
  icon: LucideIcon;
}

const LINKS: readonly NavLink[] = [
  { to: "/", key: "nav.dashboard", icon: LayoutDashboard },
  { to: "/jobs", key: "nav.jobs", icon: Briefcase },
  { to: "/companies", key: "nav.companies", icon: Building2 },
  { to: "/pipeline", key: "nav.pipeline", icon: Columns3 },
];

/** Screens that look after the data; a job seeker rarely needs them. */
const DATA_LINKS: readonly NavLink[] = [
  { to: "/review", key: "nav.review", icon: ClipboardCheck },
  { to: "/sources", key: "nav.sources", icon: Radio },
  { to: "/label", key: "nav.label", icon: Tags },
];

/** Operator tasks a build can leave out of the menu; their addresses keep working. */
const OPERATOR_PATHS: ReadonlySet<string> = new Set(["/review", "/label"]);

const SETTINGS_LINKS: readonly NavLink[] = [
  { to: "/settings", key: "nav.settings", icon: Settings },
];

const DOTS: Record<LiveStatus, string> = {
  live: "bg-good animate-pulse-ring",
  reconnecting: "animate-pulse bg-warn",
  offline: "bg-destructive",
};

/** Side navigation, the live status dot, the footer credit and the current screen. */
export function AppShell() {
  const status = useLiveEvents();
  useEffect(() => applyTheme(loadTheme()), []);
  const waiting = useReviewBoards().data?.total ?? 0;
  const dataLinks =
    import.meta.env.VITE_HIDE_OPERATOR_LINKS === "true"
      ? DATA_LINKS.filter(({ to }) => !OPERATOR_PATHS.has(to))
      : DATA_LINKS;
  const renderLink = ({ to, key, icon: Icon }: NavLink) => (
    <Link
      key={to}
      to={to}
      className="group relative flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
      activeProps={{
        className: "bg-accent! text-foreground! font-medium shadow-[inset_0_0_0_1px_var(--border)]",
      }}
      activeOptions={{ exact: to === "/", includeSearch: false }}
    >
      <Icon aria-hidden="true" className="size-4.5 shrink-0" />
      {t(key)}
      {to === "/review" && waiting > 0 && (
        <span
          data-testid="review-nav-count"
          role="img"
          aria-label={t("nav.reviewCount", { count: waiting })}
          className="ms-auto rounded-full bg-brand px-2 py-0.5 text-xs font-semibold text-primary-foreground tabular-nums"
        >
          {waiting}
        </span>
      )}
    </Link>
  );
  return (
    <div className="flex h-screen">
      <aside className="flex w-60 shrink-0 flex-col gap-6 border-e bg-card/50 p-4 backdrop-blur">
        <div className="flex items-center gap-2.5 px-2 pt-1">
          <RadarMark className="size-8 text-primary" />
          <span className="text-lg font-semibold tracking-tight">{t("app.name")}</span>
          <output
            data-testid="live-status"
            data-status={status}
            aria-label={t(`live.${status}`)}
            title={t(`live.${status}`)}
            className={`ms-auto size-2 rounded-full ${DOTS[status]}`}
          />
        </div>
        <nav aria-label={t("nav.main")} className="flex flex-col gap-1">
          {LINKS.map(renderLink)}
          <p className="mt-4 px-3 pb-1 text-xs text-muted-foreground">{t("nav.dataGroup")}</p>
          {dataLinks.map(renderLink)}
          <div className="mt-4 flex flex-col">{SETTINGS_LINKS.map(renderLink)}</div>
        </nav>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <main className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto px-8 py-6">
          <Outlet />
        </main>
        <footer className="border-t px-8 py-2 text-xs text-muted-foreground">
          {t("footer.credit")}{" "}
          <a
            className="underline underline-offset-2 hover:text-foreground"
            href="https://github.com/mluggy/techmap"
            rel="noreferrer"
          >
            {t("footer.link")}
          </a>{" "}
          {t("footer.licence")}
        </footer>
      </div>
      <Toaster />
    </div>
  );
}
