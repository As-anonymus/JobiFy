import { useState } from "react";

export interface Point {
  label: string;
  value: number;
}

const W = 320;
const H = 140;
const PAD = { l: 24, r: 8, t: 8, b: 22 };

/** A bar chart (hand-written SVG). A bar shows its value on hover, focus and tap; the same numbers sit in a hidden table. */
export function BarChart({ points, label, unit }: { points: Point[]; label: string; unit: string }) {
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(1, ...points.map((p) => p.value));
  const slot = (W - PAD.l - PAD.r) / Math.max(1, points.length);
  const bw = Math.min(12, slot * 0.4); // fine marks, like the Home board's ticks
  const ph = H - PAD.t - PAD.b;
  const skip = Math.ceil(points.length / 6); // thin the x labels on 12 weeks
  return (
    <figure className="chart" aria-label={label}>
      <figcaption className="t-section">{label}</figcaption>
      <div className="chart-box">
        <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label={label}>
          <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} stroke="var(--line)" />
          <text x={PAD.l - 4} y={PAD.t + 8} textAnchor="end" className="ax">{max}</text>
          <text x={PAD.l - 4} y={H - PAD.b} textAnchor="end" className="ax">0</text>
          {points.map((p, i) => {
            const h = (p.value / max) * ph;
            const x = PAD.l + i * slot + (slot - bw) / 2;
            return (
              <g key={i}>
                <rect
                  className={`col${active === i ? " on" : ""}`}
                  x={x}
                  y={H - PAD.b - h}
                  width={bw}
                  height={Math.max(h, 1)}
                  rx="1"
                pointerEvents="none"
                />
                {i % skip === 0 && <text x={x + bw / 2} y={H - 6} textAnchor="middle" className="ax">{p.label}</text>}
              <rect
                className="hit"
                x={PAD.l + i * slot}
                y={PAD.t}
                width={slot}
                height={H - PAD.t - PAD.b}
                fill="transparent"
                role="button"
                aria-pressed={active === i}
                tabIndex={0}
                aria-label={`${p.label}: ${p.value} ${unit}`}
                onMouseEnter={() => setActive(i)}
                onMouseLeave={() => setActive(null)}
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
                onClick={() => setActive(active === i ? null : i)}
              />
              </g>
            );
          })}
        </svg>
        {active !== null && (
          <div className="chart-tip" role="status" style={{ left: `${((PAD.l + (active + 0.5) * slot) / W) * 100}%` }}>
            {points[active].label}: {points[active].value} {unit}
          </div>
        )}
      </div>
      <table className="sr-only">
        <caption>{label}</caption>
        <thead><tr><th scope="col">Week of</th><th scope="col">{unit}</th></tr></thead>
        <tbody>
          {points.map((p, i) => <tr key={i}><th scope="row">{p.label}</th><td>{p.value}</td></tr>)}
        </tbody>
      </table>
    </figure>
  );
}
