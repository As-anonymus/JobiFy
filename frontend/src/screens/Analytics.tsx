import { useQuery } from "@tanstack/react-query";
import { ChartColumn } from "lucide-react";
import { useState } from "react";
import { apiGet } from "../api/client";
import { BarChart } from "../components/charts/BarChart";
import { LineChart } from "../components/charts/LineChart";
import { EmptyState } from "../components/EmptyState";
import { FilteredOut } from "../components/FilteredOut";
import { ErrorState } from "../components/ErrorState";
import { Segmented } from "../components/Segmented";
import { Skeleton } from "../components/Skeleton";

interface Rates {
  reply: number | null;
  interview: number | null;
  offer: number | null;
}
interface SourceRow {
  label: string;
  found: number | null;
  matched: number;
  applied: number;
  replies: number;
  interviews: number;
}
interface AnalyticsData {
  weeks: number;
  since_scanlog: string | null;
  per_week: { week_start: string; applied: number; replies: number }[];
  rates: Rates;
  prev_rates: Rates;
  sources: SourceRow[];
  // Applied cohort by matched keyword / company tag; optional so an older backend still renders.
  keywords?: BreakdownRow[];
  company_tags?: BreakdownRow[];
}
interface BreakdownRow {
  label: string;
  applied: number;
  replies: number;
  interviews: number;
}

/** "Which keyword / company type gets replies": applied, replies, interviews and the reply rate. */
function Breakdown({ title, head, rows }: { title: string; head: string; rows?: BreakdownRow[] }) {
  if (!rows?.length) return null;
  return (
    <section className="an-sec" aria-label={title}>
      <h3>{title}</h3>
      <div className="tbl-wrap">
        <table className="tbl">
          <thead>
            <tr><th scope="col">{head}</th><th scope="col">Applied</th><th scope="col">Replies</th><th scope="col">Interviews</th><th scope="col">Reply rate</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.label}>
                <th scope="row">{r.label}</th>
                <td>{r.applied}</td><td>{r.replies}</td><td>{r.interviews}</td>
                <td>{r.applied ? `${Math.round((100 * r.replies) / r.applied)}%` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

type Range = "4" | "12";
const RATES: { key: keyof Rates; label: string }[] = [
  { key: "reply", label: "Reply rate" },
  { key: "interview", label: "Interview conversion" },
  { key: "offer", label: "Offer rate" },
];

const pct = (r: number | null) => (r === null ? "—" : `${Math.round(r * 100)}%`);
const weekLabel = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

/** ▲/▼ points against the previous period; nothing when either side has no data. */
function Change({ now, prev }: { now: number | null; prev: number | null }) {
  if (now === null || prev === null) return <span className="t-meta">vs previous: —</span>;
  const d = Math.round(now * 100) - Math.round(prev * 100); // from the displayed (rounded) rates
  if (d === 0) return <span className="t-meta">No change vs previous</span>;
  return <span className={`chg ${d > 0 ? "up" : "down"}`}>{d > 0 ? "▲" : "▼"} {Math.abs(d)} pts vs previous</span>;
}

export default function Analytics() {
  const [range, setRange] = useState<Range>("4");
  const q = useQuery({
    queryKey: ["analytics", range],
    queryFn: () => apiGet<AnalyticsData>(`/api/analytics?weeks=${range}`),
    placeholderData: (prev) => prev,
  });
  const d = q.data;
  const busy = q.isPlaceholderData; // the other range is loading; its numbers are still on screen
  const weeks = (d?.per_week ?? []).map((w) => ({ label: weekLabel(w.week_start), ...w }));
  const none = !!d && d.per_week.every((w) => w.applied === 0 && w.replies === 0) && d.sources.length === 0;
  return (
    <div className={`screen analytics${busy ? " busy" : ""}`} aria-busy={busy}>
      <h2>Analytics</h2>
      <Segmented<Range> label="Range" value={range} onChange={setRange} options={[{ value: "4", label: "4 weeks" }, { value: "12", label: "12 weeks" }]} />
      {q.isError && !d && <ErrorState title="Couldn't load analytics" message={q.error instanceof Error ? q.error.message : undefined} onRetry={() => q.refetch()} />}
      {busy && <p className="t-meta" role="status">Loading {range} weeks…</p>}
      {!d && !q.isError && <Skeleton block lines={4} />}
      {d && none && <EmptyState icon={ChartColumn} title="Nothing to chart yet" hint="Applications, replies and per-source results will show up here." />}
      {d && !none && (
        <>
          <div className="an-rates">
            {RATES.map((r) => (
              <div key={r.key} className="an-rate" role="group" aria-label={r.label}>
                <div className="an-label">{r.label}</div>
                <div className="big">{pct(d.rates[r.key])}</div>
                <Change now={d.rates[r.key]} prev={d.prev_rates[r.key]} />
              </div>
            ))}
          </div>
          {weeks.length === 0 ? (
            <EmptyState icon={ChartColumn} title="No weekly data" hint="Weekly charts appear once there is something to count." />
          ) : (
            <div className="charts">
              <div className="an-chart"><BarChart label="Applications per week" unit="applications" points={weeks.map((w) => ({ label: w.label, value: w.applied }))} /></div>
              <div className="an-chart"><LineChart label="Recruiter replies per week" unit="replies" points={weeks.map((w) => ({ label: w.label, value: w.replies }))} /></div>
            </div>
          )}
          <section className="an-sec" aria-label="By source">
            <h3>By source</h3>
            <div className="tbl-wrap">
              <table className="tbl">
                <thead>
                  <tr><th scope="col">Source</th><th scope="col">Found</th><th scope="col">Matched</th><th scope="col">Applied</th><th scope="col">Replies</th><th scope="col">Interviews</th></tr>
                </thead>
                <tbody>
                  {d.sources.map((s) => (
                    <tr key={s.label}>
                      <th scope="row">{s.label}</th>
                      <td>{s.found ?? "—"}</td><td>{s.matched}</td><td>{s.applied}</td><td>{s.replies}</td><td>{s.interviews}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {d.since_scanlog && <p className="t-meta">Found counts since {weekLabel(d.since_scanlog)} (scan log start).</p>}
          </section>
          <Breakdown title="By keyword" head="Keyword" rows={d.keywords} />
          <Breakdown title="By company type" head="Company type" rows={d.company_tags} />
        </>
      )}
      {d && <FilteredOut />}
    </div>
  );
}
