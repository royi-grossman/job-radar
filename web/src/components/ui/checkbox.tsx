import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

/** The browser's own checkbox, styled. */
export function Checkbox({ className, ...props }: Omit<ComponentProps<"input">, "type">) {
  return <input type="checkbox" className={cn("size-4 accent-primary", className)} {...props} />;
}
