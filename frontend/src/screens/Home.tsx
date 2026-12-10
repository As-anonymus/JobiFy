import { useEffect, useId, useState, type ReactNode } from "react";
import { Skeleton } from "../components/Skeleton";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiGet, apiSend } from "../api/client";
import { appliesHere, isChallengeFailure } from "../api/apply";
import { LINKEDIN_LOGIN_MESSAGE, SOURCE_LABELS, isApplyPortal, isSource, lastScanLabel, nextScanLabel } from "../api/format";
import { freshHome, queuedMessage } from "../api/queued";
import type { ApplicationCard, Home as HomeData, PipelineStatus, PortalHealth } from "../api/types";
import { postingUrl } from "../components/JobCard";
import { useToast } from "../components/ToastHost";

const greeting = () => {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
};


const loginText = (portal: string) => (portal === "linkedin" ? LINKEDIN_LOGIN_MESSAGE : `Log in to ${cap(portal)} on the Mac`);

function statusOf(p: PortalHealth, paused: boolean): { cls: string; text: string } {
  if (p.health === "needs_login") return { cls: "bad", text: loginText(p.portal) };
  if (p.health === "error") return { cls: "bad", text: p.last_error || "Error" };
  if (paused || p.health === "paused") return { cls: "warn", text: "Paused" };
  return { cls: "ok", text: "Online" };
}

/** 3 s while a scan or apply is running (or watched); 15 s while jobs wait only for the gap between
 * applies; otherwise 60 s. */
export function pollInterval(portals: PortalHealth[], watching: boolean): number {
  if (watching || portals.some((p) => p.scanning || p.applying)) return 3_000;
  if (portals.some((p) => p.queued > 0 && !p.queue_wait)) return 15_000;
  return 60_000;
}

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

const SCAN_REASONS: Record<string, string> = {
  running: "Already scanning",
  paused: "Paused",
  inactive: "Outside active hours",
};
const reasonText = (reason: string, portal: string) =>
  reason === "needs_login" ? loginText(portal) : (SCAN_REASONS[reason] ?? reason);
const WATCH_GIVE_UP_MS = 60_000;

// A scan started from this phone: shown as Scanning… until the worker has been seen scanning and then idle.
type Watch = { since: number; seen: boolean; lastScan: string | null };

function PortalRow({ p, paused, onScan, scanning }: { p: PortalHealth; paused: boolean; onScan: () => void; scanning: boolean }) {
  const st = statusOf(p, paused);
  const pct = p.daily_apply_cap > 0 ? Math.min(100, Math.round((p.applied_today / p.daily_apply_cap) * 100)) : 0;
  return (
    <div className="portal">
      <div className="mac">
        <span className={`dot ${st.cls}`} aria-hidden="true" />
        <div className="main">
          <b>{st.text}</b> <span className="muted sm">· {nextScanLabel([p])}</span>
        </div>
        {!isSource(p.portal) && (
          <button className="pill" type="button" onClick={onScan} disabled={scanning}>
            {scanning ? "Scanning…" : "Scan now"}
          </button>
        )}
      </div>
      <div className="sm muted cap">
        {SOURCE_LABELS[p.portal] ?? cap(p.portal)} daily cap · {p.applied_today} / {p.daily_apply_cap}
      </div>
      <div className="bar">
        <i style={{ width: `${pct}%` }} />
      </div>
      {(p.queued > 0 || p.applying) && (
        <div className="sm queue">
          {p.applying ? "Applying now · " : ""}{p.queued} queued{p.queue_wait ? ` · ${p.queue_wait}` : ""}
        </div>
      )}
      <div className="xs muted last">{lastScanLabel(p.last_scan_at)}</div>
    </div>
  );
}

/** A titled region of the dashboard; the heading names it for screen readers (and tests). */
function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <h3 id={id}>{title}</h3>
      {children}
    </section>
  );
}

/** A failed apply's action: Retry when the app applies here; the posting when a CAPTCHA or verification
 * challenge stopped it (a retry would meet it again); otherwise the job's details (the apply endpoint
 * refuses recruiter form/mail invites and company-site jobs). */
function FailedAction({ card, retrying, onRetry }: { card: ApplicationCard; retrying: boolean; onRetry: () => void }) {
  const posting = postingUrl(card);
  const challenge = isChallengeFailure(card);
  if (challenge && posting) {
    return <a className="btn sec" href={posting} target="_blank" rel="noopener noreferrer">Open</a>;
  }
  if (appliesHere(card) && !challenge) {
    return <button type="button" className="btn sec" disabled={retrying} onClick={onRetry}>Retry</button>;
  }
  return <Link className="btn sec" to={`/job/${card.id}`}>Open</Link>;
}

const questionsText = (n: number) => (n === 0 ? "Questions to answer" : n === 1 ? "1 question" : `${n} questions`);

function NeedCard({ chip, title, sub, why, action }: { chip: string; title: string; sub: string; why: string; action: ReactNode }) {
  return (
    <div className="card need">
      <span className="chip st st-needs"><span aria-hidden="true">!</span>{chip}</span>
      <div className="t">{title}</div>
      <div className="t-meta">{sub}</div>
      <div className="t-meta why">{why}</div>
      {action}
    </div>
  );
}

const PIPELINE: { key: PipelineStatus; label: string }[] = [
  { key: "applied", label: "Applied" },
  { key: "interview", label: "Interviewing" },
  { key: "offer", label: "Offer" },
  { key: "rejected", label: "Rejected" },
];
const ZERO_PIPELINE: Record<PipelineStatus, number> = { applied: 0, interview: 0, offer: 0, rejected: 0 };

export default function Home() {
  const qc = useQueryClient();
  const { show } = useToast();
  const toast = (text: string) => show({ text });
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiGet<{ email: string; name: string }>("/api/me") });
  const name = me.data?.name || null;
  const [watch, setWatch] = useState<Record<string, Watch>>({});
  const { data, isError, error, dataUpdatedAt } = useQuery({
    queryKey: ["home"],
    queryFn: () => apiGet<HomeData>("/api/home"),
    refetchInterval: (q) => pollInterval(q.state.data?.worker.portals ?? [], Object.keys(watch).length > 0),
  });
  useEffect(() => {
    const portals = data?.worker.portals ?? [];
    let next = watch;
    const set = (portal: string, w: Watch | null) => {
      next = { ...next };
      if (w) next[portal] = w;
      else delete next[portal];
    };
    for (const [portal, w] of Object.entries(watch)) {
      const p = portals.find((x) => x.portal === portal);
      if (!p) continue;
      if (p.scanning && !w.seen) set(portal, { ...w, seen: true });
      else if (!p.scanning && w.seen) {
        set(portal, null);
        if (p.health !== "ok") toast(statusOf(p, false).text);
        else if (p.last_scan_at !== w.lastScan) toast(`${p.last_new} new matches`);
      } else if (!p.scanning && !w.seen && Date.now() - w.since > WATCH_GIVE_UP_MS) set(portal, null);
    }
    if (next !== watch) setWatch(next);
  }, [dataUpdatedAt]); // eslint-disable-line react-hooks/exhaustive-deps
  const invalidate = () => qc.invalidateQueries({ queryKey: ["home"] });
  const pauseToggle = useMutation({
    mutationFn: (paused: boolean) => apiSend<void>("POST", paused ? "/api/resume" : "/api/pause"),
    onSettled: invalidate,
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const loginOk = useMutation({
    mutationFn: (portal: string) => apiSend<void>("POST", `/api/portals/${portal}/login-ok`),
    onSettled: invalidate,
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const retry = useMutation({
    mutationFn: (id: number) => apiSend<ApplicationCard>("POST", `/api/applications/${id}/apply`),
    onSuccess: async (body, id) => {
      invalidate(); // the retried card leaves Needs you now, not at the next poll
      qc.invalidateQueries({ queryKey: ["applications"] });
      qc.invalidateQueries({ queryKey: ["application", String(id)] });
      toast(queuedMessage(await freshHome(qc), body.job.portal));
    },
    onError: (e) => {
      invalidate();
      toast(e instanceof Error ? e.message : "Request failed");
    },
  });
  const scan = useMutation({
    mutationFn: (portal: string) =>
      apiSend<{ started: boolean; reason: string }>("POST", `/api/portals/${portal}/scan`),
    onSuccess: (r, portal) => {
      if (r && !r.started) return toast(reasonText(r.reason, portal));
      const lastScan = data?.worker.portals.find((p) => p.portal === portal)?.last_scan_at ?? null;
      setWatch((w) => ({ ...w, [portal]: { since: Date.now(), seen: false, lastScan } }));
    },
    onSettled: invalidate,
    onError: (e) => {
      if (e instanceof ApiError && e.status === 409) toast("Paused — resume first");
      else if (e instanceof ApiError && e.status === 503) toast("Scanner is off");
      else toast(e instanceof Error ? e.message : "Request failed");
    },
  });

  if (isError) return <div className="screen"><p className="muted">{error instanceof Error ? error.message : "Failed to load"}</p></div>;
  if (!data) return <div className="screen"><Skeleton block lines={4} /></div>;
  const { today, worker, needs_you } = data;
  const pipeline = { ...ZERO_PIPELINE, ...data.pipeline };
  const pipelineTotal = PIPELINE.reduce((n, s) => n + pipeline[s.key], 0);
  // The other Apify sources have no login, applies or daily cap: they show up here only when they need a token.
  // LinkedIn is both: scanned by Apify, applied by Easy Apply in the app's own LinkedIn window.
  const applyPortals = worker.portals.filter((p) => isApplyPortal(p.portal));
  const appliedToday = applyPortals.reduce((n, p) => n + p.applied_today, 0);
  const dailyCap = applyPortals.reduce((n, p) => n + p.daily_apply_cap, 0);
  const loggedOut = worker.portals.filter((p) => p.health === "needs_login");
  const needsToken = worker.portals.filter((p) => p.health === "needs_token");
  return (
    <div className="screen home">
      <header className="home-head">
        <div className="main">
          <h2 className="t-title">{greeting()}{name ? `, ${name}` : ""}</h2>
          <div className="t-meta conn">
            <span className={`dot ${worker.paused ? "warn" : "ok"}`} aria-hidden="true" />
            {worker.paused ? "Paused" : "Connected"}
          </div>
        </div>
        <button
          className={`pill ${worker.paused ? "pri" : "acc"}`}
          type="button"
          onClick={() => pauseToggle.mutate(worker.paused)}
          disabled={pauseToggle.isPending}
        >
          {worker.paused ? "Resume" : "Pause"}
        </button>
      </header>

      <Section title="Needs you">
        {needs_you.length === 0 && loggedOut.length === 0 && needsToken.length === 0 ? (
          <div className="card empty">
            <span className="tick" aria-hidden="true">✓</span>
            <div>
              <div className="t">All caught up</div>
              <div className="xs muted">Nothing needs you right now.</div>
            </div>
          </div>
        ) : (
          <div className="strip">
            {loggedOut.map((p) => (
              <NeedCard
                key={`login-${p.portal}`}
                chip="Logged out"
                title={SOURCE_LABELS[p.portal] ?? cap(p.portal)}
                sub={p.portal === "linkedin" ? LINKEDIN_LOGIN_MESSAGE : "Log in on the Mac"}
                why={p.portal === "linkedin" ? "Easy Apply waits until you do; job discovery keeps running." : "Scans and applies wait until you do."}
                action={
                  <button type="button" className="btn sec" disabled={loginOk.isPending} onClick={() => loginOk.mutate(p.portal)}>
                    I've logged in again
                  </button>
                }
              />
            ))}
            {needsToken.map((p) => (
              <NeedCard
                key={`token-${p.portal}`}
                chip="Apify token"
                title={`${SOURCE_LABELS[p.portal] ?? cap(p.portal)} — ${p.last_error || "Apify token missing or invalid"}`}
                sub="Jobs from this source are paused"
                why="Add or replace the token under Profile → Connections."
                action={<Link className="btn sec" to="/profile">Add token</Link>}
              />
            ))}
            {needs_you.map((c) =>
              c.status === "failed" ? (
                <NeedCard
                  key={c.id}
                  chip="Failed"
                  title={c.job.title}
                  sub={c.job.company}
                  why={c.last_error || "The apply did not finish"}
                  action={<FailedAction card={c} retrying={retry.isPending && retry.variables === c.id} onRetry={() => retry.mutate(c.id)} />}
                />
              ) : (
                <NeedCard
                  key={c.id}
                  chip="Needs answer"
                  title={c.job.title}
                  sub={c.job.company}
                  why={questionsText(c.pending_questions.length)}
                  action={<Link className="btn sec" to={`/job/${c.id}`}>Answer</Link>}
                />
              ),
            )}
          </div>
        )}
      </Section>

      <Section title="Today">
        <div className="tiles">
          <div className="card tile"><b>{appliedToday} / {dailyCap}</b><span>Applied today</span></div>
          <div className="card tile"><b>{today.new_matches ?? 0}</b><span>New matches</span></div>
          <div className="card tile"><b>{data.replies_7d ?? 0}</b><span>Replies (7d)</span></div>
          <div className="card tile"><b>{today.mails_sent}</b><span>Mails sent</span></div>
        </div>
      </Section>

      <Section title="Pipeline">
        <div className="card pipe">
          <div className="pipe-bar" aria-hidden="true">
            {pipelineTotal > 0 &&
              PIPELINE.filter((s) => pipeline[s.key] > 0).map((s) => (
                <Link key={s.key} to={`/tracker?status=${s.key}`} tabIndex={-1} className={`bg-st-${s.key}`} style={{ flexGrow: pipeline[s.key] }} />
              ))}
          </div>
          <div className="pipe-keys">
            {PIPELINE.map((s) => (
              <Link key={s.key} to={`/tracker?status=${s.key}`} className="pipe-key">
                <b className={`st-${s.key}`}>{pipeline[s.key]}</b>
                <span><i className={`bg-st-${s.key}`} aria-hidden="true" />{s.label}</span>
              </Link>
            ))}
          </div>
        </div>
      </Section>

      <Section title="Portals">
        <div className="card worker">
          {applyPortals.map((p) => (
            <PortalRow
              key={p.portal}
              p={p}
              paused={worker.paused}
              scanning={p.scanning || p.portal in watch || (scan.isPending && scan.variables === p.portal)}
              onScan={() => scan.mutate(p.portal)}
            />
          ))}
          {applyPortals.length === 0 && <div className="muted sm">No portals yet</div>}
        </div>
      </Section>
    </div>
  );
}
