import { useState } from "react";
import { cn } from "@/lib/utils";

const SIZES = {
  sm: "size-6 rounded-md text-[0.65rem]",
  md: "size-8 rounded-lg text-xs",
  lg: "size-12 rounded-xl text-base",
  xl: "size-16 rounded-2xl text-xl",
} as const;

export type LogoSize = keyof typeof SIZES;

/** A stable 0-359 hue for a name, so a company keeps its colour. */
function hueOf(name: string): number {
  let hash = 0;
  for (const char of name) {
    hash = (hash * 31 + (char.codePointAt(0) ?? 0)) % 360;
  }
  return hash;
}

/** Companies whose logo request failed, so a list does not ask for the same missing logo twice. */
const MISSING = new Set<number>();

export interface CompanyLogoProps {
  id: number | null | undefined;
  name: string;
  hasLogo?: boolean | null;
  size?: LogoSize;
  className?: string;
}

/** A company's logo on a light tile; a coloured initial when it has none or it fails to load. */
export function CompanyLogo({ id, name, hasLogo, size = "md", className }: CompanyLogoProps) {
  const [failed, setFailed] = useState(false);
  const known = id != null && MISSING.has(id);
  const base = cn("grid shrink-0 place-items-center overflow-hidden select-none", SIZES[size]);
  // Without a flag (a posting names only the company) the logo is tried and may fall back.
  if (hasLogo !== false && id != null && !failed && !known) {
    return (
      <span
        aria-hidden="true"
        className={cn(base, "bg-white shadow-sm ring-1 ring-black/10", className)}
      >
        <img
          src={`/api/v1/companies/${id}/logo`}
          alt=""
          loading="lazy"
          decoding="async"
          onError={() => {
            MISSING.add(id);
            setFailed(true);
          }}
          className="size-full object-contain p-[12%]"
        />
      </span>
    );
  }
  const hue = hueOf(name);
  const initial = Array.from(name.trim())[0]?.toUpperCase() ?? "";
  return (
    <span
      aria-hidden="true"
      className={cn(base, "font-semibold ring-1 ring-white/10", className)}
      style={{
        background: `linear-gradient(135deg, oklch(0.5 0.12 ${hue}), oklch(0.36 0.09 ${(hue + 40) % 360}))`,
        color: `oklch(0.96 0.03 ${hue})`,
      }}
    >
      {initial}
    </span>
  );
}
