import {
  createRootRoute,
  createRoute,
  createRouter,
  type RouterHistory,
} from "@tanstack/react-router";
import { AppShell } from "../components/app-shell";
import { CompaniesScreen } from "./companies/companies-screen";
import { DashboardScreen } from "./dashboard/dashboard-screen";
import { JobsScreen } from "./jobs/jobs-screen";
import { LabelScreen } from "./label/label-screen";
import { parseCompaniesSearch, parseDashboardSearch, parseJobsSearch } from "./search";
import { SettingsScreen } from "./settings/settings-screen";

const rootRoute = createRootRoute({ component: AppShell });

const dashboardRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  validateSearch: parseDashboardSearch,
  component: DashboardScreen,
});

const jobsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/jobs",
  validateSearch: parseJobsSearch,
  component: JobsScreen,
});

const companiesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/companies",
  validateSearch: parseCompaniesSearch,
  component: CompaniesScreen,
});

const labelRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/label",
  component: LabelScreen,
});

const settingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings",
  component: SettingsScreen,
});

const routeTree = rootRoute.addChildren([
  dashboardRoute,
  jobsRoute,
  companiesRoute,
  labelRoute,
  settingsRoute,
]);

/** A new router; tests pass a memory history, the app uses the browser's. */
export function createAppRouter(options: { history?: RouterHistory } = {}) {
  return createRouter({ routeTree, history: options.history });
}

export type AppRouter = ReturnType<typeof createAppRouter>;

declare module "@tanstack/react-router" {
  interface Register {
    router: AppRouter;
  }
}
