import { useId } from "react";

/** The product mark: radar rings with a sweeping beam and one blip. */
export function RadarMark({ className }: { className?: string }) {
  const gradient = useId();
  return (
    <svg
      viewBox="0 0 32 32"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
    >
      <defs>
        <linearGradient id={gradient} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" style={{ stopColor: "var(--brand-from)" }} />
          <stop offset="1" style={{ stopColor: "var(--brand-to)" }} />
        </linearGradient>
        <radialGradient id={`${gradient}-beam`} cx="0" cy="0" r="1">
          <stop offset="0" style={{ stopColor: "var(--brand-from)", stopOpacity: 0.7 }} />
          <stop offset="1" style={{ stopColor: "var(--brand-to)", stopOpacity: 0 }} />
        </radialGradient>
      </defs>
      <circle cx="16" cy="16" r="14" stroke={`url(#${gradient})`} />
      <circle cx="16" cy="16" r="8.5" stroke={`url(#${gradient})`} opacity="0.55" />
      <circle cx="16" cy="16" r="3" fill={`url(#${gradient})`} stroke="none" />
      <g className="origin-center animate-sweep" style={{ transformOrigin: "16px 16px" }}>
        <path
          d="M16 16 L16 2 A14 14 0 0 1 28.1 9 Z"
          fill={`url(#${gradient}-beam)`}
          stroke="none"
        />
        <path
          d="M16 16 L16 2"
          stroke={`url(#${gradient})`}
          strokeWidth="1.6"
          strokeLinecap="round"
        />
      </g>
      <circle cx="22.5" cy="21" r="1.7" fill={`url(#${gradient})`} stroke="none" />
    </svg>
  );
}
