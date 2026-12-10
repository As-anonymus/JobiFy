import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { apiGet, apiSend } from "../api/client";
import { appliesHere, applyKind } from "../api/apply";
import { chipLabel, siteLabel } from "../api/format";
import { freshHome, queuedMessage } from "../api/queued";
import type { ApplicationCard, Review } from "../api/types";
import { EmptyState } from "./EmptyState";
import { ErrorState } from "./ErrorState";
import { logoColor } from "./JobCard";
import { MatchRing } from "./MatchRing";
import { Marquee } from "./Marquee";
import { Skeleton } from "./Skeleton";
import { useToast } from "./ToastHost";

/** The three best ready matches by score. */
export function RecommendedJobs() {
  const qc = useQueryClient();
  const { show } = useToast();
  const q = useQuery({ queryKey: ["review"], queryFn: () => apiGet<Review>("/api/review") });
  const apply = useMutation({
    mutationFn: (id: number) => apiSend<ApplicationCard>("POST", `/api/applications/${id}/apply`),
    onSuccess: async (card, id) => {
      for (const key of ["review", "home", "applications"]) qc.invalidateQueries({ queryKey: [key] });
      qc.invalidateQueries({ queryKey: ["application", String(id)] });
      show({ text: queuedMessage(await freshHome(qc), card.job.portal) });
    },
    onError: (e) => show({ text: e instanceof Error ? e.message : "Request failed" }),
  });
  if (q.isError && !q.data) return <ErrorState title="Couldn't load matches" message={q.error instanceof Error ? q.error.message : undefined} onRetry={() => q.refetch()} />;
  if (!q.data) return <Skeleton block lines={3} />;
  const top = [...q.data.ready].sort((a, b) => b.score - a.score).slice(0, 3);
  if (top.length === 0) return <EmptyState icon={Sparkles} title="No matches to review" hint="New matches will be listed here, best first." action={{ label: "Open Review", to: "/review" }} />;
  return (
    <div className="rec">
      {top.map((c) => {
        const { job } = c;
        const meta = [job.company, job.location_text].filter(Boolean).join(" · ");
        const url = job.external_url ?? job.url;
        return (
          <article key={c.id} className="card rec-card lift" aria-label={job.title}>
            <div className="rec-top">
              <span className="logo" aria-hidden="true" style={{ background: logoColor(job.company) }}>{job.company.charAt(0).toUpperCase()}</span>
              <div className="who">
                <Link className="jc-title" to={`/job/${c.id}`}><Marquee>{job.title}</Marquee></Link>
                <div className="t-meta"><Marquee>{meta}</Marquee></div>
                {job.salary_text && <div className="t-meta">{job.salary_text}</div>}
              </div>
              <MatchRing score={c.score} />
            </div>
            <ul className="jc-tags" aria-label="Matched skills">
              {c.matched_keywords.slice(0, 3).map((k) => <li key={k} className="chip c-acc">{k}</li>)}
              {job.job_type && <li className="chip">{chipLabel(job.job_type)}</li>}
            </ul>
            <div className="btns">
              {appliesHere(c) && (
                <button type="button" className="btn pri" disabled={apply.isPending && apply.variables === c.id} onClick={() => apply.mutate(c.id)}>Apply</button>
              )}
              {applyKind(c) === "external" && (
                <a className="btn sec" href={url} target="_blank" rel="noopener noreferrer">{siteLabel(url)}</a>
              )}
              <Link className="btn sec" to={`/job/${c.id}`}>View details</Link>
            </div>
          </article>
        );
      })}
    </div>
  );
}
