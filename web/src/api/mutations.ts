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
import { tNode } from "../strings/t";
import type { ApiError } from "./client";
import { putCompanyWatch, putJobWatch, putLabel, skipLabel } from "./endpoints";
import { queryKeys } from "./query-keys";
import type {
  CompaniesPage,
  CompanyRow,
  JobDrawer,
  JobRow,
  JobsPage,
  LabelBody,
  LabelProgress,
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

type Snapshot = [QueryKey, unknown][];

/** Stops running fetches from overwriting the change, and remembers what to put back. */
async function snapshot(client: QueryClient, keys: readonly QueryKey[]): Promise<Snapshot> {
  await Promise.all(keys.map((queryKey) => client.cancelQueries({ queryKey })));
  return keys.flatMap((queryKey) => client.getQueriesData({ queryKey }));
}

function rollBack(client: QueryClient, saved: Snapshot | undefined, name: string): void {
  for (const [key, data] of saved ?? []) {
    client.setQueryData(key, data);
  }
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
  return useMutation<WatchResult, ApiError, WatchVariables, Snapshot>({
    mutationFn: ({ id, watched }) => putJobWatch(api, id, watched),
    onMutate: async ({ id, watched }) => {
      const drawer = [...queryKeys.jobAll(), id];
      const saved = await snapshot(client, [queryKeys.jobsAll(), drawer]);
      client.setQueriesData<JobDrawer>({ queryKey: drawer }, (data) =>
        data === undefined ? data : { ...data, watched, watch_reasons: reasons(data, watched) },
      );
      mapRows<JobRow, JobsPage>(client, queryKeys.jobsAll(), (row) =>
        row.id === id ? { ...row, watch_reasons: reasons(row, watched) } : row,
      );
      return saved;
    },
    onError: (_error, { name }, saved) => rollBack(client, saved, name),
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
  return useMutation<WatchResult, ApiError, WatchVariables, Snapshot>({
    mutationFn: ({ id, watched }) => putCompanyWatch(api, id, watched),
    onMutate: async ({ id, watched }) => {
      const saved = await snapshot(client, [queryKeys.companiesAll()]);
      mapRows<CompanyRow, CompaniesPage>(client, queryKeys.companiesAll(), (row) =>
        row.id === id ? { ...row, watched } : row,
      );
      return saved;
    },
    onError: (_error, { name }, saved) => rollBack(client, saved, name),
    onSettled: () => {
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
