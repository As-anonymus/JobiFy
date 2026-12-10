import { LINKEDIN_LOGIN_MESSAGE, SOURCE_LABELS, isApplyPortal, isSource, lastScanLabel, nextScanLabel } from "../api/format";
import type { PortalHealth } from "../api/types";
import { logoColor } from "./JobCard";
import { Marquee } from "./Marquee";

export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const portalName = (portal: string) => SOURCE_LABELS[portal] ?? cap(portal);
export const loginText = (portal: string) => (portal === "linkedin" ? LINKEDIN_LOGIN_MESSAGE : `Log in to ${cap(portal)} on the Mac`);

export function statusOf(p: PortalHealth, paused: boolean): { cls: string; text: string } {
  if (p.health === "needs_login") return { cls: "bad", text: loginText(p.portal) };
  if (p.health === "error") return { cls: "bad", text: p.last_error || "Error" };
  if (p.health === "needs_token") return { cls: "bad", text: p.last_error || "Apify token missing or invalid" };
  if (paused || p.paused || p.health === "paused") return { cls: "warn", text: "Paused" };
  return { cls: "ok", text: "Online" };
}

/** One source of jobs: monogram, health, scanning state, today's apply cap (apply portals only), last and next scan, and its own Pause / Resume. */
export function SourceCard({ p, globalPaused, scanning, onScan, onTogglePause, toggling }: {
  p: PortalHealth;
  globalPaused: boolean;
  scanning: boolean;
  onScan: () => void;
  onTogglePause: () => void;
  toggling: boolean;
}) {
  const st = statusOf(p, globalPaused);
  const name = portalName(p.portal);
  const pct = p.daily_apply_cap > 0 ? Math.min(100, Math.round((p.applied_today / p.daily_apply_cap) * 100)) : 0;
  return (
    <article className="card src lift" aria-label={name}>
      <div className="src-head">
        <span className="logo" aria-hidden="true" style={{ background: logoColor(name) }}>{name.charAt(0)}</span>
        <div className="main">
          <div className="t"><Marquee>{name}</Marquee></div>
          <div className="src-st">
            <span className={`dot ${st.cls}`} aria-hidden="true" />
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
          {p.applying ? "Applying now · " : ""}{p.queued} queued{p.queue_wait ? ` · ${p.queue_wait}` : ""}
        </div>
      )}
      <div className="xs muted last">{lastScanLabel(p.last_scan_at)}</div>
      <div className="src-acts">
        {!isSource(p.portal) && (
          <button className="pill" type="button" onClick={onScan} disabled={scanning}>
            {scanning ? "Scanning…" : "Scan now"}
          </button>
        )}
        <button className="pill acc" type="button" aria-label={`${p.paused ? "Resume" : "Pause"} ${name}`} disabled={toggling} onClick={onTogglePause}>
          {p.paused ? "Resume" : "Pause"}
        </button>
      </div>
    </article>
  );
}
