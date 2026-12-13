import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const BASE =
  "h-9 rounded-md border bg-card px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring";

export function Input({ className, ...props }: ComponentProps<"input">) {
  return <input className={cn(BASE, className)} {...props} />;
}
