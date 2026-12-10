import type { LucideIcon } from "lucide-react";
import { Sparkline } from "./Sparkline";

/** The change against the previous period as a signed percentage, or null when it can't be told (no previous data). */
export function pctChange(cur: number | null | undefined, prev: number | null | undefined): number | null {
  if (cur == null || prev == null || prev === 0) return null;
  return Math.round(((cur - prev) / prev) * 100);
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
  return (
    <div className="card metric lift" role="group" aria-label={label}>
      <div className="m-top">
        <span className="m-ico" aria-hidden="true"><Icon size={16} /></span>
        <span className="m-label">{label}</span>
      </div>
      <b className="m-val">{value ?? "—"}</b>
      <Change pct={pct} text={changeText} />
      {series && <Sparkline values={series} label={label} />}
    </div>
  );
}
