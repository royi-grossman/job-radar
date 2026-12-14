import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

/** The browser's own checkbox, styled. */
export function Checkbox({ className, ...props }: Omit<ComponentProps<"input">, "type">) {
  return (
    <input
      type="checkbox"
      className={cn(
        "size-4 shrink-0 cursor-pointer appearance-none rounded-[5px] border bg-card/60 transition-colors checked:border-transparent checked:bg-tick checked:bg-center focus-visible:ring-2 focus-visible:ring-ring",
        className,
      )}
      {...props}
    />
  );
}
