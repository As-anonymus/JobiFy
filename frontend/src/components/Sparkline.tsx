import { useId } from "react";

/** A small trend line (hand-written SVG). The same numbers sit in a visually hidden table for screen readers. */
export function Sparkline({ values, label, unit = "Count" }: { values: number[]; label: string; unit?: string }) {
  const id = useId();
  const w = 100;
  const h = 28;
  const max = Math.max(1, ...values);
  const step = values.length > 1 ? w / (values.length - 1) : w;
  const pts = values.map((v, i) => [i * step, h - 3 - (v / max) * (h - 6)] as const);
  const line = pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  return (
    <>
      <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label={`${label}, last ${values.length} days`}>
        <defs>
          <linearGradient id={id} x1="0" x2="1" y1="0" y2="0">
            <stop offset="0" stopColor="var(--accent)" />
            <stop offset="1" stopColor="var(--violet)" />
          </linearGradient>
        </defs>
        {values.length > 1 && <polyline points={line} fill="none" stroke={`url(#${id})`} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />}
      </svg>
      <table className="sr-only">
        <caption>{label}, last {values.length} days</caption>
        <thead><tr><th scope="col">Day</th><th scope="col">{unit}</th></tr></thead>
        <tbody>
          {values.map((v, i) => (
            <tr key={i}><th scope="row">{values.length - 1 - i === 0 ? "Today" : `${values.length - 1 - i} days ago`}</th><td>{v}</td></tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
