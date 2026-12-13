import type { UseMutationResult } from "@tanstack/react-query";
import type { ApiError } from "./client";
import type { LabelBody, LabelProgress, WatchResult } from "./types";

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

/** Optimistic: cached rows and the drawer change at once and roll back with a toast on error. */
export function useJobWatch(): UseMutationResult<WatchResult, ApiError, WatchVariables> {
  throw new Error("not implemented");
}

/** Optimistic, like `useJobWatch`, on the cached company rows. */
export function useCompanyWatch(): UseMutationResult<WatchResult, ApiError, WatchVariables> {
  throw new Error("not implemented");
}

export function useSaveLabel(): UseMutationResult<LabelProgress, ApiError, SaveLabelVariables> {
  throw new Error("not implemented");
}

/** The variable is the posting id. */
export function useSkipLabel(): UseMutationResult<LabelProgress, ApiError, number> {
  throw new Error("not implemented");
}
