import type { LucideIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { prefersReducedMotion } from "./Marquee";
import { Sparkline } from "./Sparkline";

/** The change against the previous period as a signed percentage, or null when it can't be told (no previous data). */
export function pctChange(cur: number | null | undefined, prev: number | null | undefined): number | null {
  if (cur == null || prev == null || prev === 0) return null;
  return Math.round(((cur - prev) / prev) * 100);
}

/** The number to show while it counts up (~600 ms, ease-out) to `target`, from 0 on first appearance and from the last shown value after. */
export function useCountUp(target: number | null | undefined, ms = 600): number | null {
  const [shown, setShown] = useState<number | null>(() => (target == null || prefersReducedMotion() ? (target ?? null) : 0));
  const cur = useRef(shown);
  useEffect(() => {
    if (target == null || prefersReducedMotion()) {
      cur.current = target ?? null;
      setShown(target ?? null);
      return;
    }
    const from = cur.current ?? 0;
    const t0 = performance.now();
    let id = 0;
    const tick = (now: number) => {
      const k = Math.min(1, (now - t0) / ms);
      const n = Math.round(from + (target - from) * (1 - (1 - k) ** 3));
      cur.current = n;
      setShown(n);
      if (k < 1) id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [target, ms]);
  return shown;
}

function Change({ pct, text }: { pct?: number | null; text?: string }) {
  if (text) return <span className="chg flat">{text}</span>;
  if (pct == null) return <span className="chg flat">—</span>;
  if (pct === 0) return <span className="chg flat">● 0%</span>;
  return <span className={`chg ${pct > 0 ? "up" : "down"}`}>{pct > 0 ? "▲" : "▼"} {Math.abs(pct)}%</span>;
}

/** An icon, a big number ("—" when there is none), the change against the last period, and a 14-day sparkline. */
export function MetricCard({ icon: Icon, label, value, pct, changeText, series }: {
  icon: LucideIcon;
  label: string;
  value: number | null | undefined;
  /** Change against the previous 7 days, in percent. */
  pct?: number | null;
  /** Replaces the arrow, e.g. "+4 this week". */
  changeText?: string;
  series?: number[];
}) {
  const shown = useCountUp(value);
  return (
    <div className="card metric lift" role="group" aria-label={label}>
      <div className="m-top">
        <span className="m-ico" aria-hidden="true"><Icon size={16} /></span>
        <span className="m-label">{label}</span>
      </div>
      <b className="m-val">
        {/* The final number is the text; the count-up is a decoration drawn from data-v. */}
        {value == null ? "—" : <><span className="sr-only">{value}</span><span className="cu" aria-hidden="true" data-v={shown ?? value} /></>}
      </b>
      <Change pct={pct} text={changeText} />
      {series && <Sparkline values={series} label={label} />}
    </div>
  );
}
