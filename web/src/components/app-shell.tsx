import { Link, Outlet } from "@tanstack/react-router";
import {
  Briefcase,
  Building2,
  LayoutDashboard,
  type LucideIcon,
  Settings,
  Tags,
} from "lucide-react";
import { useEffect } from "react";
import { applyTheme, loadTheme } from "../lib/theme";
import type { LiveStatus } from "../live/controller";
import { useLiveEvents } from "../live/use-live-events";
import type { StringKey } from "../strings/t";
import { t } from "../strings/t";
import { RadarMark } from "./radar-mark";
import { Toaster } from "./ui/sonner";

const LINKS: readonly { to: string; key: StringKey; icon: LucideIcon }[] = [
  { to: "/", key: "nav.dashboard", icon: LayoutDashboard },
  { to: "/jobs", key: "nav.jobs", icon: Briefcase },
  { to: "/companies", key: "nav.companies", icon: Building2 },
  { to: "/label", key: "nav.label", icon: Tags },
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
          {LINKS.map(({ to, key, icon: Icon }) => (
            <Link
              key={to}
              to={to}
              className="group relative flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
              activeProps={{
                className:
                  "bg-accent! text-foreground! font-medium shadow-[inset_0_0_0_1px_var(--border)]",
              }}
              activeOptions={{ exact: to === "/", includeSearch: false }}
            >
              <Icon aria-hidden="true" className="size-4.5 shrink-0" />
              {t(key)}
            </Link>
          ))}
        </nav>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <main className="flex min-h-0 flex-1 flex-col gap-5 overflow-auto p-8">
          <Outlet />
        </main>
        <footer className="border-t px-8 py-2.5 text-xs text-muted-foreground">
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
