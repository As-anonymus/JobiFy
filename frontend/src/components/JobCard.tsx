import { useId, type MouseEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { chipLabel, INBOX_URL } from "../api/format";
import type { ApplicationCard } from "../api/types";
import { CompanyTags, RatingBadge } from "./CompanyBits";
import { MatchRing } from "./MatchRing";

const LOGO_COLORS = ["#0ea5e9", "#ef4444", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899", "#14b8a6", "#6366f1"];

export function logoColor(name: string): string {
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return LOGO_COLORS[h % LOGO_COLORS.length];
}

/** "3h ago" since a job was posted, or null when unknown. */
export function postedAgo(iso: string | null): string | null {
  if (!iso) return null;
  const mins = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 60) return `${mins}m ago`;
  if (mins < 60 * 24) return `${Math.floor(mins / 60)}h ago`;
  return `${Math.floor(mins / (60 * 24))}d ago`;
}

const NOT_EASY_APPLY = "Not Easy Apply \u2014 apply on the company site";

/** Why a Review card needs a second look: sent back from LinkedIn, or not yet known to be Easy Apply. */
function cardWarning(card: ApplicationCard): string | null {
  if (card.status !== "matched") return null;
  if (card.last_error === NOT_EASY_APPLY) return "Sent back: not Easy Apply — apply on the company site";
  if (card.linkedin_unchecked) return "Easy Apply not confirmed yet — may open the company site";
  return null;
}

export const EFFORT_LABEL: Record<string, string> = {
  app: "App can apply", form: "Quick form", account: "Needs an account", hand: "By hand",
};

/** Where the posting lives: the company site, else the portal's page; null for an invite whose only
 * address is the shared Naukri inbox (not a job page). */
export function postingUrl(card: ApplicationCard): string | null {
  const { job } = card;
  if (card.invite && !job.external_url && job.url === INBOX_URL) return null;
  return job.external_url ?? job.url;
}

/**
 * The Review list card: letter logo, title, "company · location · posted", up to 3 tags, a match ring, salary, up to 3
 * matched skills, a quick action and a ⋯ button. Tapping the card (or its title link) opens job details at `/job/:id`; links and buttons
 * inside keep their own action. `children` (invite or answer blocks) sit below and do not navigate.
 */
export function ReviewCard({ card, note, action, onMore, rail, children }: {
  card: ApplicationCard;
  /** A status rail on the row's left edge, e.g. "needs" or "idle" (Review's lists). */
  rail?: string;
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
    card.status === "matched" && card.effort && EFFORT_LABEL[card.effort],
    card.portal_label || chipLabel(job.portal),
    card.invite ? "Invite" : card.found_label,
    job.work_mode && chipLabel(job.work_mode),
  ].filter(Boolean).slice(0, 4) as string[];
  const meta = [job.company, job.location_text, postedAgo(job.posted_at)].filter(Boolean).join(" · ");
  const rest = [job.location_text, postedAgo(job.posted_at)].filter(Boolean).join(" · ");
  // With a rating, it sits right after the company name; otherwise the line is plain text.
  const metaLine = card.company?.rating != null ? <>{job.company} <RatingBadge company={card.company} />{rest && ` · ${rest}`}</> : meta;
  const open = (e: MouseEvent) => {
    if (!(e.target as Element).closest("a, button")) navigate(to);
  };
  return (
    <article className={`card jc${rail ? ` rail-${rail}` : ""}`} aria-labelledby={titleId}>
      <div className="jc-row">
        {/* Mouse/touch convenience only: the title link is the keyboard and screen-reader path. */}
        <div className="jc-main" onClick={open}>
          <div className="logo plain" aria-hidden="true">
            {job.company.charAt(0).toUpperCase()}
          </div>
          <div className="who">
            <Link id={titleId} className="jc-title" to={to}>{job.title}</Link>
            <div className="t-meta jc-meta">{metaLine}</div>
            {job.salary_text && <div className="t-meta jc-salary">{job.salary_text}</div>}
            {note && <div className="t-meta">{note}</div>}
            {cardWarning(card) && <div className="t-meta jc-warn">{cardWarning(card)}</div>}
            <CompanyTags company={card.company} />
            {card.matched_keywords.length > 0 && (
              <ul className="jc-tags" aria-label="Matched skills">
                {card.matched_keywords.slice(0, 3).map((k) => <li key={k} className="chip c-acc">{k}</li>)}
              </ul>
            )}
            {card.fit != null && <div className="t-meta jc-fit">Fit {card.fit}%</div>}
            {(card.missing_skills?.length ?? 0) > 0 && (
              <div className="t-meta jc-missing">Missing: {card.missing_skills!.join(", ")}</div>
            )}
            {tags.length > 0 && (
              <ul className="jc-tags" aria-label="Tags">
                {tags.map((t, i) => <li key={i} className="chip">{t}</li>)}
              </ul>
            )}
          </div>
          <MatchRing score={card.score} />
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
