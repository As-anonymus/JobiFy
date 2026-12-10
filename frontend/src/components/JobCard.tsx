import { useId, type MouseEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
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

/** Where the posting lives: the company site, else the portal's page; null for an invite whose only
 * address is the shared Naukri inbox (not a job page). */
export function postingUrl(card: ApplicationCard): string | null {
  const { job } = card;
  if (card.invite && !job.external_url && job.url === INBOX_URL) return null;
  return job.external_url ?? job.url;
}

/**
 * The Review list card: letter logo, title, "company · location · posted", up to 3 tags, a quick action
 * and a ⋯ button. Tapping the card (or its title link) opens job details at `/job/:id`; links and buttons
 * inside keep their own action. `children` (invite or answer blocks) sit below and do not navigate.
 */
export function ReviewCard({ card, note, action, onMore, children }: {
  card: ApplicationCard;
  /** A meta line under "company · location", e.g. "Skipped · 2h ago". */
  note?: string;
  action?: ReactNode;
  onMore?: () => void;
  children?: ReactNode;
}) {
  const navigate = useNavigate();
  const titleId = useId();
  const { job } = card;
  const to = `/job/${card.id}`;
  const tags = [
    card.portal_label || chipLabel(job.portal),
    card.invite ? "Invite" : card.found_label,
    job.work_mode && chipLabel(job.work_mode),
  ].filter(Boolean).slice(0, 3) as string[];
  const meta = [job.company, job.location_text, postedAgo(job.posted_at)].filter(Boolean).join(" · ");
  const open = (e: MouseEvent) => {
    if (!(e.target as Element).closest("a, button")) navigate(to);
  };
  return (
    <article className="card jc" aria-labelledby={titleId}>
      <div className="jc-row">
        {/* Mouse/touch convenience only: the title link is the keyboard and screen-reader path. */}
        <div className="jc-main" onClick={open}>
          <div className="logo" aria-hidden="true" style={{ background: logoColor(job.company) }}>
            {job.company.charAt(0).toUpperCase()}
          </div>
          <div className="who">
            <Link id={titleId} className="jc-title" to={to}>{job.title}</Link>
            <div className="t-meta">{meta}</div>
            {note && <div className="t-meta">{note}</div>}
            {tags.length > 0 && (
              <ul className="jc-tags" aria-label="Tags">
                {tags.map((t, i) => <li key={i} className="chip">{t}</li>)}
              </ul>
            )}
          </div>
        </div>
        {(action || onMore) && (
          <div className="jc-acts">
            {action}
            {onMore && (
              <button type="button" className="icon-btn" aria-label="More actions" onClick={onMore}>
                <span aria-hidden="true">⋯</span>
              </button>
            )}
          </div>
        )}
      </div>
      {children}
    </article>
  );
}
