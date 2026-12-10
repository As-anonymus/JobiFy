import type { ReactNode } from "react";
import { chipLabel, INBOX_URL } from "../api/format";
import type { ApplicationCard } from "../api/types";

const LOGO_COLORS = ["#0ea5e9", "#ef4444", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899", "#14b8a6", "#6366f1"];

export function logoColor(name: string): string {
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return LOGO_COLORS[h % LOGO_COLORS.length];
}

function postedAgo(iso: string | null): string | null {
  if (!iso) return null;
  const mins = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 60) return `${mins}m ago`;
  if (mins < 60 * 24) return `${Math.floor(mins / 60)}h ago`;
  return `${Math.floor(mins / (60 * 24))}d ago`;
}

export function JobCard({ card, actions }: { card: ApplicationCard; actions?: ReactNode }) {
  const { job } = card;
  const chips = [
    card.portal_label || (job.portal && chipLabel(job.portal)),
    !card.invite && card.found_label,
    postedAgo(job.posted_at),
    job.work_mode && chipLabel(job.work_mode),
    job.job_type && chipLabel(job.job_type),
    job.salary_text,
  ].filter(Boolean) as string[];
  return (
    <div className="card job">
      <div className="co">
        <div className="logo" style={{ background: logoColor(job.company) }}>
          {job.company.charAt(0).toUpperCase()}
        </div>
        <div className="who">
          <div className="t">
            {card.invite && !job.external_url && job.url === INBOX_URL ? (
              job.title
            ) : (
              <a href={job.url} target="_blank" rel="noopener">
                {job.title}<span className="ext" aria-hidden="true">↗</span>
              </a>
            )}
          </div>
          <div className="muted sm">
            {job.company} · {job.location_text}
          </div>
        </div>
        <span className="score">{card.score}</span>
      </div>
      <div className="chips">
        {chips.map((c) => (
          <span key={c} className="chip">
            {c}
          </span>
        ))}
        {card.invite && <span className="chip c-acc">Invite</span>}
        {job.external_kind === "other" && <span className="chip c-warn">Apply on company site</span>}
      </div>
      {card.matched_keywords.length > 0 && (
        <div className="sm match">Matches <b>{card.matched_keywords.join(", ")}</b></div>
      )}
      {actions}
    </div>
  );
}
