import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const BASE =
  "h-9 rounded-lg border bg-card/60 px-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring";

/** The browser's own select, styled. */
export function Select({ className, ...props }: ComponentProps<"select">) {
  return <select className={cn(BASE, className)} {...props} />;
}
