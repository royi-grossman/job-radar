import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-lg text-sm font-medium outline-none transition-[background-color,box-shadow,opacity,transform] active:scale-[0.98] focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50",
  {
    variants: {
      variant: {
        default:
          "bg-brand text-primary-foreground shadow-[0_4px_20px_-6px_var(--glow)] hover:brightness-110",
        outline: "border bg-card/60 hover:bg-accent",
        ghost: "hover:bg-accent",
      },
      size: { default: "h-9 px-3", sm: "h-7 px-2", icon: "size-8" },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

export function Button({
  className,
  variant,
  size,
  type = "button",
  ...props
}: ComponentProps<"button"> & VariantProps<typeof buttonVariants>) {
  const classes = cn(buttonVariants({ variant, size }), className);
  return <button type={type} className={classes} {...props} />;
}
