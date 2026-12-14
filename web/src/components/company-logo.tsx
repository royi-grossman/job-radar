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

/** A company's logo on a light tile; the coloured initial shows until the image has loaded. */
export function CompanyLogo({ id, name, hasLogo, size = "md", className }: CompanyLogoProps) {
  const [failed, setFailed] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const known = id != null && MISSING.has(id);
  // Without a flag (a posting names only the company) the logo is tried and may fall back.
  const tryImage = hasLogo !== false && id != null && !failed && !known;
  const hue = hueOf(name);
  const initial = Array.from(name.trim())[0]?.toUpperCase() ?? "";
  return (
    <span
      aria-hidden="true"
      className={cn(
        "relative grid shrink-0 place-items-center overflow-hidden font-semibold select-none ring-1",
        SIZES[size],
        loaded ? "shadow-sm ring-black/10" : "ring-white/10",
        className,
      )}
      style={{
        background: `linear-gradient(135deg, oklch(0.5 0.12 ${hue}), oklch(0.36 0.09 ${(hue + 40) % 360}))`,
        color: `oklch(0.96 0.03 ${hue})`,
      }}
    >
      {initial}
      {tryImage && (
        <img
          ref={(node) => {
            // A cached image can finish before React attaches onLoad.
            if (node?.complete && node.naturalWidth > 0) {
              setLoaded(true);
            }
          }}
          src={`/api/v1/companies/${id}/logo`}
          alt=""
          decoding="async"
          onLoad={() => setLoaded(true)}
          onError={() => {
            MISSING.add(id);
            setFailed(true);
          }}
          className={cn(
            "absolute inset-0 size-full bg-white object-contain p-[6%] transition-opacity duration-300",
            loaded ? "opacity-100" : "opacity-0",
          )}
        />
      )}
    </span>
  );
}
