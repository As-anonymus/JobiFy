import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiGet, apiSend } from "../api/client";
import { chipLabel } from "../api/format";
import { useToast } from "./ToastHost";

interface Suggestion { id: string; profile: string; gain: number; text: string; button: string }
interface MissedJob { id: number; portal: string; title: string; company: string; url: string; location: string; labels: string[] }
export interface FilteredReport {
  days: number;
  total: number;
  reasons: { reason: string; label: string; count: number }[];
  suggestions: Suggestion[];
  jobs: MissedJob[];
}
const FIRST = 5;
const PORTALS: Record<string, string> = { linkedin: "LinkedIn", linkedin_posts: "LinkedIn posts", careers: "Company careers" };

/** Jobs that match the owner's skills but that one of their settings hid: why, and what to change. */
export function FilteredOut() {
  const qc = useQueryClient();
  const { show } = useToast();
  const [all, setAll] = useState(false);
  const q = useQuery({ queryKey: ["filtered-out"], queryFn: () => apiGet<FilteredReport>("/api/analytics/filtered") });
  const change = useMutation({
    mutationFn: (s: Suggestion) => apiSend<FilteredReport>("POST", "/api/analytics/filtered/apply", { id: s.id }),
    onSuccess: (report) => {
      if (report) qc.setQueryData(["filtered-out"], report);
      qc.invalidateQueries({ queryKey: ["profiles"] });
      show({ text: "Search profile changed. The next scan brings these jobs." });
    },
    onError: (e) => {
      show({ text: e instanceof Error ? e.message : "Couldn't change the profile" });
      qc.invalidateQueries({ queryKey: ["filtered-out"] });
    },
  });
  const d = q.data;
  if (!d) return q.isError ? <p className="t-meta">Couldn't load the filtered-out jobs.</p> : null;
  const most = Math.max(1, ...d.reasons.map((r) => r.count));
  const profiles = new Set(d.suggestions.map((s) => s.profile)).size;
  return (
    <section className="an-sec" aria-label="Filtered out">
      <h3>Matched your skills, but filtered out</h3>
      {d.total === 0 ? (
        <p className="t-meta">None in the last {d.days} days. Jobs show up here when your settings hide one that fits your skills.</p>
      ) : (
        <>
          <p className="t-meta">{d.total} job{d.total === 1 ? "" : "s"} in the last {d.days} days, each counted once.</p>
          <ul className="fo-why">
            {d.reasons.map((r) => (
              <li key={r.reason}>
                <span className="fo-label">{r.label}</span>
                <span className="fo-bar" aria-hidden="true"><i style={{ width: `${(100 * r.count) / most}%` }} /></span>
                <b>{r.count}</b>
              </li>
            ))}
          </ul>
          {d.suggestions.length > 0 && (
            <>
              <h4 className="fo-sub">What you could change</h4>
              <ul className="fo-tips">
                {d.suggestions.map((s) => (
                  <li key={s.id}>
                    <span>{s.text}{profiles > 1 && <span className="t-meta"> ({s.profile})</span>}</span>
                    <button type="button" className="btn" disabled={change.isPending} onClick={() => change.mutate(s)}>{s.button}</button>
                  </li>
                ))}
              </ul>
              <p className="t-meta">A change applies to every site. Where Auto-apply is on, new matches are applied to by themselves. You can change it back in Profile.</p>
            </>
          )}
          <h4 className="fo-sub">The jobs</h4>
          <ul className="fo-jobs">
            {(all ? d.jobs : d.jobs.slice(0, FIRST)).map((j) => (
              <li key={j.id}>
                {/^https?:/.test(j.url) ? <a href={j.url} target="_blank" rel="noreferrer">{j.title}</a> : <b>{j.title}</b>}
                <span className="t-meta">{[j.company, j.location, PORTALS[j.portal] ?? chipLabel(j.portal)].filter(Boolean).join(" · ")}</span>
                <span className="fo-reason">{j.labels.join(", ")}</span>
              </li>
            ))}
          </ul>
          {d.jobs.length > FIRST && (
            <button type="button" className="btn" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show ${d.jobs.length} jobs`}</button>
          )}
        </>
      )}
    </section>
  );
}
