import { act, render, waitFor } from "@testing-library/react";
import { toast } from "sonner";
import { expect, test } from "vitest";
import { Toaster } from "@/components/ui/sonner";
import { applyTheme } from "@/lib/theme";

test("toasts follow a change of theme", async () => {
  applyTheme("dark");
  render(<Toaster />);
  act(() => {
    toast("saved");
  });
  const themed = () => document.querySelector("[data-sonner-theme]");
  await waitFor(() => expect(themed()).toHaveAttribute("data-sonner-theme", "dark"));

  act(() => applyTheme("light"));

  await waitFor(() => expect(themed()).toHaveAttribute("data-sonner-theme", "light"));
});
