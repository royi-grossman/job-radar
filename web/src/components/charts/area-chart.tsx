import { useEffect, useId, useRef, useState } from "react";

export interface AreaPoint {
  /** Text for the axis and the readout, such as "13 Dec". */
  label: string;
  value: number;
}

const DEFAULT_W = 600;
const DEFAULT_H = 150;
const PAD_TOP = 16;
const PAD_BOTTOM = 26;
const PAD_X = 8;

/** A smooth filled line over time. Values are readable on hover and in the axis text. */
export function AreaChart({
  points,
  label,
  readout,
}: {
  points: readonly AreaPoint[];
  /** Accessible name of the chart. */
  label: string;
  /** The text shown for the point under the pointer. */
  readout: (point: AreaPoint) => string;
}) {
  const id = useId();
  const plot = useRef<HTMLDivElement>(null);
  // The drawing is as large as its box, so the chart fills the card without stretching text.
  const [size, setSize] = useState({ w: DEFAULT_W, h: DEFAULT_H });
  const { w: W, h: H } = size;
  useEffect(() => {
    const node = plot.current;
    if (node === null || typeof ResizeObserver === "undefined") {
      return undefined;
    }
    const measure = () => {
      if (node.clientWidth > 0 && node.clientHeight > 0) {
        setSize({ w: node.clientWidth, h: node.clientHeight });
      }
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const [active, setActive] = useState<number | null>(null);
  const count = points.length;
  const max = Math.max(1, ...points.map((point) => point.value));
  const plotH = H - PAD_TOP - PAD_BOTTOM;
  const x = (index: number) => PAD_X + (count > 1 ? (index / (count - 1)) * (W - 2 * PAD_X) : 0);
  const y = (value: number) => PAD_TOP + plotH * (1 - value / max);
  const coords = points.map((point, index) => [x(index), y(point.value)] as const);

  let line = "";
  for (const [index, [px, py]] of coords.entries()) {
    if (index === 0) {
      line = `M${px.toFixed(1)} ${py.toFixed(1)}`;
    } else {
      const [qx, qy] = coords[index - 1] as readonly [number, number];
      const mid = (qx + px) / 2;
      line += ` C${mid.toFixed(1)} ${qy.toFixed(1)} ${mid.toFixed(1)} ${py.toFixed(1)} ${px.toFixed(1)} ${py.toFixed(1)}`;
    }
  }
  const baseline = PAD_TOP + plotH;
  const area =
    count > 0
      ? `${line} L${x(count - 1).toFixed(1)} ${baseline} L${x(0).toFixed(1)} ${baseline} Z`
      : "";
  const ticks = [0, 0.5, 1].map((share) => ({ share, value: Math.round(max * share) }));
  const labelAt = [0, Math.floor((count - 1) / 2), count - 1].filter(
    (index, position, all) => index >= 0 && all.indexOf(index) === position,
  );
  const current = active === null ? undefined : points[active];

  return (
    <div className="flex h-full min-h-0 flex-col gap-1">
      <p aria-live="polite" className="h-5 shrink-0 text-sm tabular-nums text-muted-foreground">
        {current && readout(current)}
      </p>
      <div ref={plot} className="relative min-h-24 flex-1">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          role="img"
          aria-label={label}
          className="absolute inset-0 size-full overflow-visible"
          onPointerLeave={() => setActive(null)}
          onPointerMove={(event) => {
            const box = event.currentTarget.getBoundingClientRect();
            if (box.width > 0 && count > 0) {
              const at = ((event.clientX - box.left) / box.width) * W;
              const index = Math.round(((at - PAD_X) / (W - 2 * PAD_X)) * (count - 1));
              setActive(Math.max(0, Math.min(count - 1, index)));
            }
          }}
        >
          <defs>
            <linearGradient id={`${id}-fill`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" style={{ stopColor: "var(--brand-from)", stopOpacity: 0.45 }} />
              <stop offset="1" style={{ stopColor: "var(--brand-to)", stopOpacity: 0 }} />
            </linearGradient>
            <linearGradient id={`${id}-stroke`} x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" style={{ stopColor: "var(--brand-to)" }} />
              <stop offset="1" style={{ stopColor: "var(--brand-from)" }} />
            </linearGradient>
          </defs>
          {ticks.map(({ share, value }) => (
            <g key={share}>
              <line
                x1={PAD_X}
                x2={W - PAD_X}
                y1={y(max * share)}
                y2={y(max * share)}
                className="stroke-border"
                strokeDasharray={share === 0 ? undefined : "3 5"}
              />
              <text
                x={W - PAD_X}
                y={y(max * share) - 4}
                textAnchor="end"
                className="fill-muted-foreground text-[10px] tabular-nums"
              >
                {value}
              </text>
            </g>
          ))}
          {count > 0 && <path d={area} fill={`url(#${id}-fill)`} />}
          {count > 0 && (
            <path
              d={line}
              fill="none"
              stroke={`url(#${id}-stroke)`}
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              style={{ filter: "drop-shadow(0 0 6px var(--glow))" }}
            />
          )}
          {labelAt.map((index) => (
            <text
              key={index}
              x={x(index)}
              y={H - 6}
              textAnchor={index === 0 ? "start" : index === count - 1 ? "end" : "middle"}
              className="fill-muted-foreground text-[11px]"
            >
              {points[index]?.label}
            </text>
          ))}
          {active !== null && coords[active] && (
            <g>
              <line
                x1={coords[active][0]}
                x2={coords[active][0]}
                y1={PAD_TOP}
                y2={baseline}
                className="stroke-primary"
                strokeOpacity="0.4"
              />
              <circle
                cx={coords[active][0]}
                cy={coords[active][1]}
                r="4.5"
                className="fill-background stroke-primary"
                strokeWidth="2"
              />
            </g>
          )}
        </svg>
      </div>
    </div>
  );
}
