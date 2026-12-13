import { Link, Outlet } from "@tanstack/react-router";
import { useEffect } from "react";
import { applyTheme, loadTheme } from "../lib/theme";
import type { LiveStatus } from "../live/controller";
import { useLiveEvents } from "../live/use-live-events";
import { t } from "../strings/t";
import { Toaster } from "./ui/sonner";

const LINKS = [
  { to: "/", key: "nav.dashboard" },
  { to: "/jobs", key: "nav.jobs" },
  { to: "/companies", key: "nav.companies" },
  { to: "/label", key: "nav.label" },
  { to: "/settings", key: "nav.settings" },
] as const;

const DOTS: Record<LiveStatus, string> = {
  live: "bg-primary",
  reconnecting: "animate-pulse bg-muted-foreground",
  offline: "bg-destructive",
};

/** Side navigation, the live status dot, the footer credit and the current screen. */
export function AppShell() {
  const status = useLiveEvents();
  useEffect(() => applyTheme(loadTheme()), []);
  return (
    <div className="flex h-screen">
      <div className="flex w-48 shrink-0 flex-col gap-4 border-e p-4">
        <div className="flex items-center gap-2 font-semibold">
          {t("app.name")}
          <output
            data-testid="live-status"
            data-status={status}
            aria-label={t(`live.${status}`)}
            title={t(`live.${status}`)}
            className={`size-2 rounded-full ${DOTS[status]}`}
          />
        </div>
        <nav aria-label={t("nav.main")} className="flex flex-col gap-1">
          {LINKS.map((link) => (
            <Link
              key={link.to}
              to={link.to}
              className="rounded-md px-2 py-1 hover:bg-accent"
              activeProps={{ className: "bg-accent font-medium" }}
              activeOptions={{ exact: link.to === "/", includeSearch: false }}
            >
              {t(link.key)}
            </Link>
          ))}
        </nav>
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <main className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto p-6">
          <Outlet />
        </main>
        <footer className="border-t px-6 py-2 text-xs text-muted-foreground">
          {t("footer.credit")}{" "}
          <a className="underline" href="https://github.com/mluggy/techmap" rel="noreferrer">
            {t("footer.link")}
          </a>{" "}
          {t("footer.licence")}
        </footer>
      </div>
      <Toaster />
    </div>
  );
}
