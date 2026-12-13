import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { Filters } from "@/routes/jobs/filters";

test("a half-typed year stays in the box and a full date replaces the history entry", () => {
  const onChange = vi.fn();
  render(<Filters search={{}} companyName="" onChange={onChange} />);
  const since = screen.getByLabelText("Seen since");

  fireEvent.change(since, { target: { value: "0002-12-01" } });
  expect(onChange).not.toHaveBeenCalled();
  expect(since).toHaveValue("0002-12-01");

  fireEvent.change(since, { target: { value: "2026-12-01" } });
  expect(onChange).toHaveBeenLastCalledWith({ seen_since: "2026-12-01" }, true);
});
