import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const BASE =
  "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap";

export function Badge({ className, ...props }: ComponentProps<"span">) {
  return <span className={cn(BASE, className)} {...props} />;
}
