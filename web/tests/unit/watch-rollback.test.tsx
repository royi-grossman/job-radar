import { renderHook, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import { useCompanyWatch } from "@/api/mutations";
import { queryKeys } from "@/api/query-keys";
import type { CompaniesPage } from "@/api/types";
import { createFakeApi, json } from "../support/fake-api";
import { companyRow } from "../support/fixtures";
import { createHarness, wrapperFor } from "../support/render";

test("a failed star leaves another star in place", async () => {
  let fail: (response: Response) => void = () => {};
  const api = createFakeApi({
    "PUT /api/v1/companies/1/watch": () =>
      new Promise<Response>((resolve) => {
        fail = resolve;
      }),
    "PUT /api/v1/companies/2/watch": () => ({ watched: true }),
  });
  const { services } = createHarness({ api });
  const key = queryKeys.companies({});
  services.queryClient.setQueryData(key, {
    pages: [{ items: [companyRow({ id: 1 }), companyRow({ id: 2 })], next_cursor: null }],
    pageParams: [null],
  });
  const watched = () =>
    services.queryClient
      .getQueryData<{ pages: CompaniesPage[] }>(key)
      ?.pages[0]?.items.map((row) => row.watched);
  const { result } = renderHook(() => [useCompanyWatch(), useCompanyWatch()] as const, {
    wrapper: wrapperFor(services),
  });

  result.current[0].mutate({ id: 1, watched: true, name: "One" });
  await waitFor(() => expect(api.calls).toHaveLength(1));
  result.current[1].mutate({ id: 2, watched: true, name: "Two" });
  await waitFor(() => expect(result.current[1].isSuccess).toBe(true));
  fail(json({}, 500));

  await waitFor(() => expect(watched()).toEqual([false, true]));
});
