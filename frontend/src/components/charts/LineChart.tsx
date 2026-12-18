import { useState } from "react";
import type { Point } from "./BarChart";

const W = 320;
const H = 140;
const PAD = { l: 24, r: 10, t: 10, b: 22 };

/** A line chart (hand-written SVG). A point shows its value on hover, focus and tap; the same numbers sit in a hidden table. */
export function LineChart({ points, label, unit }: { points: Point[]; label: string; unit: string }) {
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(1, ...points.map((p) => p.value));
  const pw = W - PAD.l - PAD.r;
  const ph = H - PAD.t - PAD.b;
  const xy = points.map((p, i) => [PAD.l + (points.length > 1 ? (i / (points.length - 1)) * pw : pw / 2), PAD.t + ph - (p.value / max) * ph] as const);
  const slot = pw / Math.max(1, points.length - 1);
  const skip = Math.ceil(points.length / 6);
  return (
    <figure className="chart" aria-label={label}>
      <figcaption className="t-section">{label}</figcaption>
      <div className="chart-box">
        <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label={label}>
          <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} stroke="var(--line)" />
          <text x={PAD.l - 4} y={PAD.t + 6} textAnchor="end" className="ax">{max}</text>
          <text x={PAD.l - 4} y={H - PAD.b} textAnchor="end" className="ax">0</text>
          {points.length > 1 && <polyline points={xy.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ")} fill="none" stroke="var(--wire)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />}
          {xy.map(([x, y], i) => (
            <g key={i}>
              <circle
                className={`dot${active === i ? " on" : ""}`}
                cx={x}
                cy={y}
                r={active === i ? 4.5 : 3}
                pointerEvents="none"
              />
              {i % skip === 0 && <text x={x} y={H - 6} textAnchor={points.length > 1 && i === 0 ? "start" : points.length > 1 && i === points.length - 1 ? "end" : "middle"} className="ax">{points[i].label}</text>}
            <rect
              className="hit"
              x={x - slot / 2}
              y={PAD.t}
              width={slot}
              height={H - PAD.t - PAD.b}
              fill="transparent"
              role="button"
              aria-pressed={active === i}
              tabIndex={0}
              aria-label={`${points[i].label}: ${points[i].value} ${unit}`}
              onMouseEnter={() => setActive(i)}
              onMouseLeave={() => setActive(null)}
              onFocus={() => setActive(i)}
              onBlur={() => setActive(null)}
              onClick={() => setActive(active === i ? null : i)}
            />
            </g>
          ))}
        </svg>
        {active !== null && (
          <div className="chart-tip" role="status" style={{ left: `${(xy[active][0] / W) * 100}%` }}>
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
