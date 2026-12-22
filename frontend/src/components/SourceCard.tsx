import { LINKEDIN_LOGIN_MESSAGE, SOURCE_LABELS, isApplyPortal, isSource, lastScanLabel, nextScanLabel } from "../api/format";
import type { Funnel, PortalHealth } from "../api/types";
import { SourceLogo } from "./SourceLogo";
import { TryAgainButton } from "./TryAgainButton";

export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const portalName = (portal: string) => SOURCE_LABELS[portal] ?? cap(portal);
export const loginText = (portal: string) => (portal === "linkedin" ? LINKEDIN_LOGIN_MESSAGE : `${cap(portal)} needs you to sign in: tap Sign in`);

export function statusOf(p: PortalHealth, paused: boolean): { cls: string; text: string } {
  if (p.health === "needs_login") return { cls: "bad", text: loginText(p.portal) };
  if (p.health === "error") return { cls: "bad", text: p.last_error || "Error" };
  if (p.health === "offline") return { cls: "warn", text: "No internet, waiting" };
  if (p.health === "needs_token") return { cls: "bad", text: p.last_error || "Apify token missing or invalid" };
  if (paused || p.paused || p.health === "paused") return { cls: "warn", text: "Paused" };
  return { cls: "ok", text: "Online" };
}

/** Paused, or its apply queue stopped after failures in a row: either way the card offers Resume. */
export const resumable = (p: PortalHealth) =>
  !!p.paused || (p.health === "error" && (p.last_error ?? "").startsWith("Stopped after"));

/** A site error that Resume does not cover, or no internet: the card offers Try again. */
export const retryable = (p: PortalHealth) => !resumable(p) && (p.health === "error" || p.health === "offline");

const REASONS: Record<string, string> = {
  blocked: "blocked", too_old: "too old", work_mode: "work mode", job_type: "job type", company_type: "company type",
  location: "location", experience: "experience", salary: "salary", keywords: "few keywords", invite_rules: "invite rules",
};

/** Today's scans in one line: found, new, and the top two reasons jobs were filtered out. */
export function funnelText(f: Funnel): string {
  const top = Object.entries(f.filtered_by).sort((a, b) => b[1] - a[1]).slice(0, 2)
    .map(([r, n]) => `${REASONS[r] ?? r} ${n}`).join(", ");
  return `Today: found ${f.seen} · new ${f.new} · filtered ${f.filtered}${top ? ` (${top})` : ""}`;
}

/** The card's left rail and dot: go online, signal when it needs a sign-in, stop when broken, dust when paused. */
function railOf(p: PortalHealth, paused: boolean): { rail: string; dot: string } {
  if (p.health === "needs_login") return { rail: "rail-needs", dot: "warn" };
  if (p.health === "error" || p.health === "needs_token") return { rail: "rail-failed", dot: "bad" };
  if (paused || p.paused || p.health === "paused" || p.health === "offline") return { rail: "rail-idle", dot: "idle" };
  return { rail: "rail-sent", dot: "ok" };
}

const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** One source of jobs: monogram, health, scanning state, today's apply cap (apply portals only), last and next scan, and its own Pause / Resume. */
export function SourceCard({ p, globalPaused, scanning, onScan, onTogglePause, toggling, onQueueAll, queueing }: {
  p: PortalHealth;
  globalPaused: boolean;
  scanning: boolean;
  onScan: () => void;
  onTogglePause: () => void;
  toggling: boolean;
  onQueueAll?: () => void;
  queueing?: boolean;
}) {
  const ready = p.ready_to_queue ?? 0;
  const nextApply = !p.queue_wait && p.next_apply_at && Date.parse(p.next_apply_at) > Date.now() ? ` · next about ${clock(p.next_apply_at)}` : "";
  const st = statusOf(p, globalPaused);
  const { rail, dot } = railOf(p, globalPaused);
  const name = portalName(p.portal);
  const pct = p.daily_apply_cap > 0 ? Math.min(100, Math.round((p.applied_today / p.daily_apply_cap) * 100)) : 0;
  return (
    <article className={`card src lift ${rail}`} aria-label={name}>
      <div className="src-head">
        <SourceLogo portal={p.portal} name={name} />
        <div className="main">
          <div className="t"><span className="clip1" title={name}>{name}</span></div>
          <div className="src-st">
            <span className={`dot ${dot}`} aria-hidden="true" />
            <b>{st.text}</b>
            {scanning && <span className="spin-ring" aria-hidden="true" />}
          </div>
        </div>
      </div>
      <div className="xs muted">{nextScanLabel([p])}</div>
      {isApplyPortal(p.portal) && (
        <>
          <div className="sm muted cap">{name} daily cap · {p.applied_today} / {p.daily_apply_cap}</div>
          <div className="bar"><i style={{ width: `${pct}%` }} /></div>
        </>
      )}
      {(p.queued > 0 || p.applying) && (
        <div className="sm queue">
          {p.applying ? "Applying now · " : ""}{p.queued} queued{p.queue_wait ? ` · ${p.queue_wait}` : ""}{nextApply}
        </div>
      )}
      {ready > 0 && <div className="sm muted">{ready} in Review it can apply itself</div>}
      {p.funnel && p.funnel.seen > 0 && <div className="xs muted funnel">{funnelText(p.funnel)}</div>}
      {p.stuck && <div className="sm src-warn" role="status">⚠ {p.stuck}</div>}
      <div className="xs muted last">{lastScanLabel(p.last_scan_at)}</div>
      <div className="src-acts">
        {retryable(p) && <TryAgainButton portal={p.portal} className="pill" />}
        {!isSource(p.portal) && !retryable(p) && (
          <button className="pill" type="button" onClick={onScan} disabled={scanning}>
            {scanning ? "Scanning…" : "Scan now"}
          </button>
        )}
        {ready > 0 && onQueueAll && (
          <button className="pill pri" type="button" aria-label={`Queue all ${ready} ${name} jobs`} disabled={queueing} onClick={onQueueAll}>
            {queueing ? "Queueing…" : `Queue all (${ready})`}
          </button>
        )}
        <button className="pill acc" type="button" aria-label={`${resumable(p) ? "Resume" : "Pause"} ${name}`} disabled={toggling} onClick={onTogglePause}>
          {resumable(p) ? "Resume" : "Pause"}
        </button>
      </div>
    </article>
  );
}
