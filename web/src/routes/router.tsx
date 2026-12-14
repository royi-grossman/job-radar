import {
  createRootRoute,
  createRoute,
  createRouter,
  lazyRouteComponent,
  type RouterHistory,
} from "@tanstack/react-router";
import { AppShell } from "../components/app-shell";
import {
  parseCompaniesSearch,
  parseCompanySearch,
  parseDashboardSearch,
  parseJobsSearch,
} from "./search";

const rootRoute = createRootRoute({ component: AppShell });

const dashboardRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  validateSearch: parseDashboardSearch,
  component: lazyRouteComponent(() => import("./dashboard/dashboard-screen"), "DashboardScreen"),
});

const jobsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/jobs",
  validateSearch: parseJobsSearch,
  component: lazyRouteComponent(() => import("./jobs/jobs-screen"), "JobsScreen"),
});

const companiesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/companies",
  validateSearch: parseCompaniesSearch,
  component: lazyRouteComponent(() => import("./companies/companies-screen"), "CompaniesScreen"),
});

const labelRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/label",
  component: lazyRouteComponent(() => import("./label/label-screen"), "LabelScreen"),
});

const settingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings",
  component: lazyRouteComponent(() => import("./settings/settings-screen"), "SettingsScreen"),
});

const companyRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/companies/$id",
  validateSearch: parseCompanySearch,
  component: lazyRouteComponent(() => import("./company/company-screen"), "CompanyScreen"),
});

const sourcesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/sources",
  component: lazyRouteComponent(() => import("./sources/sources-screen"), "SourcesScreen"),
});

const reviewRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/review",
  component: lazyRouteComponent(() => import("./review/review-screen"), "ReviewScreen"),
});

const pipelineRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/pipeline",
  component: lazyRouteComponent(() => import("./pipeline/pipeline-screen"), "PipelineScreen"),
});

const routeTree = rootRoute.addChildren([
  dashboardRoute,
  jobsRoute,
  companiesRoute,
  companyRoute,
  sourcesRoute,
  reviewRoute,
  pipelineRoute,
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
