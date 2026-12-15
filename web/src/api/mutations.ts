import {
  type InfiniteData,
  type QueryClient,
  type QueryKey,
  type UseMutationResult,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { createElement } from "react";
import { toast } from "sonner";
import { useServices } from "../services";
import { t, tNode } from "../strings/t";
import type { ApiError } from "./client";
import {
  deleteProfile,
  putBoardDecision,
  putCompanyWatch,
  putJobWatch,
  putLabel,
  putProfile,
  skipLabel,
} from "./endpoints";
import { queryKeys } from "./query-keys";
import type {
  BoardDecision,
  CompaniesPage,
  CompanyDetail,
  CompanyRow,
  JobDrawer,
  JobRow,
  JobsPage,
  LabelBody,
  LabelProgress,
  Profile,
  ProfileBody,
  ReviewBoards,
  WatchResult,
} from "./types";

export interface WatchVariables {
  /** A posting id or a company id. */
  id: number;
  watched: boolean;
  /** Shown in the message when the call fails. */
  name: string;
}

export interface SaveLabelVariables {
  postingId: number;
  body: LabelBody;
}

/** Puts back what one toggle changed, leaving other rows as they are now. */
type Undo = () => void;

/** Stops running fetches from overwriting an optimistic change. */
async function hold(client: QueryClient, keys: readonly QueryKey[]): Promise<void> {
  await Promise.all(keys.map((queryKey) => client.cancelQueries({ queryKey })));
}

function cachedRows<Row>(client: QueryClient, queryKey: QueryKey): Row[] {
  return client
    .getQueriesData<InfiniteData<{ items: Row[] }>>({ queryKey })
    .flatMap(([, data]) => data?.pages.flatMap((page) => page.items) ?? []);
}

function rollBack(undo: Undo | undefined, name: string): void {
  undo?.();
  toast.error(tNode("errors.watchFailed", { name: createElement("bdi", { key: "name" }, name) }));
}

/** Applies `change` to every cached row of an infinite list. */
function mapRows<Row, Page extends { items: Row[] }>(
  client: QueryClient,
  queryKey: QueryKey,
  change: (row: Row) => Row,
): void {
  client.setQueriesData<InfiniteData<Page>>({ queryKey }, (data) =>
    data === undefined
      ? data
      : { ...data, pages: data.pages.map((page) => ({ ...page, items: page.items.map(change) })) },
  );
}

function reasons(row: JobRow | JobDrawer, watched: boolean): JobRow["watch_reasons"] {
  const others = row.watch_reasons.filter((reason) => reason !== "posting");
  return watched ? [...others, "posting"] : others;
}

/** Optimistic: cached rows and the drawer change at once and roll back with a toast on error. */
export function useJobWatch(): UseMutationResult<WatchResult, ApiError, WatchVariables> {
  const { api } = useServices();
  const client = useQueryClient();
  return useMutation<WatchResult, ApiError, WatchVariables, Undo>({
    mutationFn: ({ id, watched }) => putJobWatch(api, id, watched),
    onMutate: async ({ id, watched }) => {
      const drawerKey = [...queryKeys.jobAll(), id];
      await hold(client, [queryKeys.jobsAll(), drawerKey]);
      const drawer = client
        .getQueriesData<JobDrawer>({ queryKey: drawerKey })
        .find(([, data]) => data !== undefined)?.[1];
      const row = cachedRows<JobRow>(client, queryKeys.jobsAll()).find((other) => other.id === id);
      const listed = (row ?? drawer)?.watch_reasons.includes("posting") ?? !watched;
      const starred = drawer?.watched ?? listed;

      const apply = (inDrawer: boolean, inRows: boolean) => {
        client.setQueriesData<JobDrawer>({ queryKey: drawerKey }, (data) =>
          data === undefined
            ? data
            : { ...data, watched: inDrawer, watch_reasons: reasons(data, inRows) },
        );
        mapRows<JobRow, JobsPage>(client, queryKeys.jobsAll(), (other) =>
          other.id === id ? { ...other, watch_reasons: reasons(other, inRows) } : other,
        );
      };
      apply(watched, watched);
      return () => apply(starred, listed);
    },
    onError: (_error, { name }, undo) => rollBack(undo, name),
    onSettled: (_data, _error, { id }) => {
      void client.invalidateQueries({ queryKey: queryKeys.jobsAll() });
      void client.invalidateQueries({ queryKey: [...queryKeys.jobAll(), id] });
    },
  });
}

/** Optimistic, like `useJobWatch`, on the cached company rows. */
export function useCompanyWatch(): UseMutationResult<WatchResult, ApiError, WatchVariables> {
  const { api } = useServices();
  const client = useQueryClient();
  return useMutation<WatchResult, ApiError, WatchVariables, Undo>({
    mutationFn: ({ id, watched }) => putCompanyWatch(api, id, watched),
    onMutate: async ({ id, watched }) => {
      await hold(client, [queryKeys.companiesAll()]);
      const before =
        cachedRows<CompanyRow>(client, queryKeys.companiesAll()).find((row) => row.id === id)
          ?.watched ?? !watched;
      const apply = (value: boolean) =>
        mapRows<CompanyRow, CompaniesPage>(client, queryKeys.companiesAll(), (row) =>
          row.id === id ? { ...row, watched: value } : row,
        );
      const page = client.getQueryData<CompanyDetail>(queryKeys.company(id));
      const setPage = (value: boolean) =>
        client.setQueryData<CompanyDetail>(queryKeys.company(id), (data) =>
          data === undefined ? data : { ...data, watched: value },
        );
      apply(watched);
      setPage(watched);
      return () => {
        apply(before);
        setPage(page?.watched ?? before);
      };
    },
    onError: (_error, { name }, undo) => rollBack(undo, name),
    onSettled: (_data, _error, { id }) => {
      void client.invalidateQueries({ queryKey: queryKeys.company(id) });
      // A watched company also changes the Watchlist tab and the drawer.
      for (const queryKey of [queryKeys.companiesAll(), queryKeys.jobsAll(), queryKeys.jobAll()]) {
        void client.invalidateQueries({ queryKey });
      }
    },
  });
}

/** Loads the next posting and the new counts before the call counts as done. */
function afterLabel(client: QueryClient): Promise<void> {
  return client.invalidateQueries({ queryKey: queryKeys.label() });
}

export function useSaveLabel(): UseMutationResult<LabelProgress, ApiError, SaveLabelVariables> {
  const { api } = useServices();
  const client = useQueryClient();
  return useMutation<LabelProgress, ApiError, SaveLabelVariables>({
    mutationFn: ({ postingId, body }) => putLabel(api, postingId, body),
    onSuccess: () => afterLabel(client),
  });
}

/** The variable is the posting id. */
export function useSkipLabel(): UseMutationResult<LabelProgress, ApiError, number> {
  const { api } = useServices();
  const client = useQueryClient();
  return useMutation<LabelProgress, ApiError, number>({
    mutationFn: (postingId) => skipLabel(api, postingId),
    onSuccess: () => afterLabel(client),
  });
}

/** Fit and score depend on the profile, so everything that shows them is fetched again. */
function afterProfile(client: QueryClient, profile: Profile): Promise<unknown> {
  client.setQueryData<Profile>(queryKeys.profile(), profile);
  return Promise.all(
    [
      queryKeys.jobsAll(),
      queryKeys.jobAll(),
      queryKeys.dashboard(),
      queryKeys.charts(),
      queryKeys.label(),
    ].map((queryKey) => client.invalidateQueries({ queryKey })),
  );
}

export function useSaveProfile(): UseMutationResult<Profile, ApiError, ProfileBody> {
  const { api } = useServices();
  const client = useQueryClient();
  return useMutation<Profile, ApiError, ProfileBody>({
    mutationFn: (body) => putProfile(api, body),
    onSuccess: (profile) => afterProfile(client, profile),
  });
}

export function useResetProfile(): UseMutationResult<Profile, ApiError, void> {
  const { api } = useServices();
  const client = useQueryClient();
  return useMutation<Profile, ApiError, void>({
    mutationFn: () => deleteProfile(api),
    onSuccess: (profile) => afterProfile(client, profile),
  });
}

export interface BoardDecisionVariables {
  id: number;
  decision: "approve" | "reject";
}

/** Optimistic: the board leaves the queue at once and comes back, at its place, when the call fails. */
export function useBoardDecision(): UseMutationResult<
  BoardDecision,
  ApiError,
  BoardDecisionVariables,
  ReviewBoards | undefined
> {
  const { api } = useServices();
  const client = useQueryClient();
  return useMutation<BoardDecision, ApiError, BoardDecisionVariables, ReviewBoards | undefined>({
    mutationFn: ({ id, decision }) => putBoardDecision(api, id, decision),
    onMutate: async ({ id }) => {
      await hold(client, [queryKeys.reviewBoards()]);
      const before = client.getQueryData<ReviewBoards>(queryKeys.reviewBoards());
      client.setQueryData<ReviewBoards>(queryKeys.reviewBoards(), (data) =>
        data === undefined
          ? data
          : {
              items: data.items.filter((item) => item.id !== id),
              total: Math.max(0, data.total - 1),
            },
      );
      return before;
    },
    onError: (_error, _variables, before) => {
      client.setQueryData(queryKeys.reviewBoards(), before);
      toast.error(t("review.undoFailed"));
    },
    onSettled: () => {
      // An approved board changes what the company pages, the dashboard and the sources show.
      for (const queryKey of [
        queryKeys.reviewBoards(),
        queryKeys.companiesAll(),
        queryKeys.companyAll(),
        queryKeys.companiesSummary(),
        queryKeys.dashboard(),
        queryKeys.charts(),
        queryKeys.sources(),
      ]) {
        void client.invalidateQueries({ queryKey });
      }
    },
  });
}
