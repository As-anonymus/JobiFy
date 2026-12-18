import { useEffect, useId, useRef, useState, type ReactNode, type Ref } from "react";
import { Bell, ChevronDown, BriefcaseBusiness, CalendarCheck, MessageSquareReply, Sparkles } from "lucide-react";
import { Skeleton } from "../components/Skeleton";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiGet, apiSend } from "../api/client";
import { appliesHere, isChallengeFailure } from "../api/apply";
import { SignInButton } from "../components/SignInButton";
import { LINKEDIN_LOGIN_MESSAGE, formatLocal, isApplyPortal, relativeTime } from "../api/format";
import { freshHome, queuedMessage } from "../api/queued";
import type { ApplicationCard, Home as HomeData, InboxSignal, PipelineStatus, PortalHealth } from "../api/types";
import { ActivityFeed } from "../components/ActivityFeed";
import { ErrorState } from "../components/ErrorState";
import { AutomationOverview, nextScanShort } from "../components/AutomationOverview";
import { MetricCard, pctChange } from "../components/MetricCard";
import { PipelineBar } from "../components/PipelineBar";
import { RecommendedJobs } from "../components/RecommendedJobs";
import { Carousel } from "../components/Carousel";
import { SourceCard, loginText, portalName, statusOf, resumable } from "../components/SourceCard";
import { postingUrl } from "../components/JobCard";
import { useToast } from "../components/ToastHost";

const greeting = () => {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
};


/** 3 s while a scan or apply is running (or watched); 15 s while jobs wait only for the gap between
 * applies; otherwise 60 s. */
export function pollInterval(portals: PortalHealth[], watching: boolean): number {
  if (watching || portals.some((p) => p.scanning || p.applying)) return 3_000;
  if (portals.some((p) => p.queued > 0 && !p.queue_wait)) return 15_000;
  return 60_000;
}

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

/** A titled region of the dashboard; the heading names it for screen readers (and tests). */
function Section({ title, className, ref, collapseKey, children }:
  { title: string; className?: string; ref?: Ref<HTMLElement>; collapseKey?: string; children: ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(() => !collapseKey || localStorage.getItem(collapseKey) !== "closed");
  const toggle = () => {
    setOpen((was) => {
      if (collapseKey) localStorage.setItem(collapseKey, was ? "closed" : "open");
      return !was;
    });
  };
  return (
    <section aria-labelledby={id} className={className} ref={ref}>
      {collapseKey ? (
        <h3 id={id}>
          <button type="button" className="sect-toggle" aria-expanded={open} onClick={toggle}>
            {title}
            <ChevronDown size={18} aria-hidden="true" className={open ? "chev open" : "chev"} />
          </button>
        </h3>
      ) : (
        <h3 id={id}>{title}</h3>
      )}
      {open && children}
    </section>
  );
}

/** A failed apply's action: Retry when the app applies here; the posting when a CAPTCHA or verification
 * challenge stopped it (a retry would meet it again); otherwise the job's details (the apply endpoint
 * refuses recruiter form/mail invites and company-site jobs). */
function FailedAction({ card, retrying, onRetry, skipping, onSkip }: {
  card: ApplicationCard; retrying: boolean; onRetry: () => void; skipping: boolean; onSkip: () => void;
}) {
  const posting = postingUrl(card);
  const challenge = isChallengeFailure(card);
  const main = challenge && posting ? (
    <a className="btn sec" href={posting} target="_blank" rel="noopener noreferrer">Open</a>
  ) : appliesHere(card) && !challenge ? (
    <button type="button" className="btn sec" disabled={retrying} onClick={onRetry}>Retry</button>
  ) : (
    <Link className="btn sec" to={`/job/${card.id}`}>Open</Link>
  );
  return (
    <span className="need-acts">
      {main}
      <button type="button" className="btn ter" aria-label={`Skip ${card.job.title}`} disabled={skipping} onClick={onSkip}>Skip</button>
    </span>
  );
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

/** Skip every failed job, or every job waiting for answers, in one go (each asks first). */
function NeedsBulk({ counts, busy, onSkipAll }: {
  counts?: Partial<Record<"failed" | "needs_answer", number>>; busy: boolean;
  onSkipAll: (status: "failed" | "needs_answer", n: number) => void;
}) {
  const failed = counts?.failed ?? 0;
  const needs = counts?.needs_answer ?? 0;
  if (!failed && !needs) return null;
  return (
    <div className="need-bulk">
      {failed > 0 && (
        <button type="button" className="btn ter" disabled={busy} onClick={() => onSkipAll("failed", failed)}>
          Skip all failed ({failed})
        </button>
      )}
      {needs > 0 && (
        <button type="button" className="btn ter" disabled={busy} onClick={() => onSkipAll("needs_answer", needs)}>
          Skip all needing answers ({needs})
        </button>
      )}
    </div>
  );
}

const SIGNAL_CHIP: Record<InboxSignal["kind"], string> = {
  interview: "Interview?", shortlisted: "Shortlisted?", assessment: "Test?", rejection: "Rejection?", offer: "Offer?",
  outreach: "Recruiter reached out",
};
const MARK_LABEL: Record<NonNullable<InboxSignal["mark_as"]>, string> = { interview: "Mark interview", rejected: "Mark rejected", offer: "Mark offer" };

/** Emails the local model read as news about an application. The tracker changes only on a tap. */
function InboxSignals() {
  const qc = useQueryClient();
  const { show } = useToast();
  const signals = useQuery({ queryKey: ["inbox-signals"], queryFn: () => apiGet<InboxSignal[]>("/api/inbox/signals"), retry: false });
  const done = () => {
    void qc.invalidateQueries({ queryKey: ["inbox-signals"] });
    void qc.invalidateQueries({ queryKey: ["home"] });
  };
  const accept = useMutation({ mutationFn: (id: number) => apiSend("POST", `/api/inbox/signals/${id}/accept`), onSuccess: done });
  const dismiss = useMutation({ mutationFn: (id: number) => apiSend("POST", `/api/inbox/signals/${id}/dismiss`), onSuccess: done });
  const track = useMutation({
    mutationFn: (id: number) => apiSend("POST", `/api/inbox/signals/${id}/track`),
    onSuccess: () => {
      done();
      void qc.invalidateQueries({ queryKey: ["applications"] });
      show({ text: "Added to Tracker: their next emails are matched to it" });
    },
  });
  const ignore = useMutation({ mutationFn: (id: number) => apiSend("POST", `/api/inbox/signals/${id}/ignore`), onSuccess: done });
  const busy = accept.isPending || dismiss.isPending || track.isPending || ignore.isPending;
  const list = signals.data ?? [];
  if (list.length === 0) return null;
  return (
    <Section title="Emails about your jobs" className="span2">
      <div className="strip">
        {list.map((s) => s.kind === "outreach" ? (
          <NeedCard
            key={s.id}
            chip={SIGNAL_CHIP.outreach}
            title={s.title}
            sub={`${s.company}${s.sender ? ` · from ${s.sender}` : ""}`}
            why={`“${s.evidence}”`}
            action={
              <div className="btns">
                <button type="button" className="btn sec" disabled={busy} onClick={() => track.mutate(s.id)}>Add to Tracker</button>
                <button type="button" className="btn sec" disabled={busy} onClick={() => ignore.mutate(s.id)}>Dismiss</button>
              </div>
            }
          />
        ) : (
          <NeedCard
            key={s.id}
            chip={SIGNAL_CHIP[s.kind] ?? "Email"}
            title={s.title}
            sub={`${s.company} · email: ${s.subject}`}
            why={`“${s.evidence}”`}
            action={
              <div className="btns">
                <button type="button" className="btn sec" disabled={busy} onClick={() => accept.mutate(s.id)}>
                  {s.mark_as ? MARK_LABEL[s.mark_as] : "Mark"}
                </button>
                <button type="button" className="btn sec" disabled={busy} onClick={() => dismiss.mutate(s.id)}>
                  Not right
                </button>
              </div>
            }
          />
        ))}
      </div>
    </Section>
  );
}

const ZERO_PIPELINE: Record<PipelineStatus, number> = { applied: 0, interview: 0, offer: 0, rejected: 0 };

export default function Home() {
  const qc = useQueryClient();
  const { show } = useToast();
  const toast = (text: string) => show({ text });
  const needsRef = useRef<HTMLElement>(null);
  const bellRef = useRef<HTMLDivElement>(null);
  const [bellOpen, setBellOpen] = useState(false);
  useEffect(() => {
    if (!bellOpen) return;
    const onDown = (e: PointerEvent) => { if (!bellRef.current?.contains(e.target as Node)) setBellOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setBellOpen(false); };
    document.addEventListener("pointerdown", onDown);
    window.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onDown); window.removeEventListener("keydown", onKey); };
  }, [bellOpen]);
  const [watch, setWatch] = useState<Record<string, Watch>>({});
  const { data, isError, error, dataUpdatedAt, refetch } = useQuery({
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
  const sourcePause = useMutation({
    mutationFn: ({ portal, paused }: { portal: string; paused: boolean }) =>
      apiSend<void>("POST", `/api/portals/${portal}/${paused ? "resume" : "pause"}`),
    onMutate: async ({ portal, paused }) => {
      await qc.cancelQueries({ queryKey: ["home"] });
      const previous = qc.getQueryData<HomeData>(["home"]);
      qc.setQueryData<HomeData>(["home"], (h) => h && { ...h, worker: { ...h.worker, portals: h.worker.portals.map((p) => (p.portal === portal ? { ...p, paused: !paused } : p)) } });
      return { previous };
    },
    onError: (e, _v, ctx) => {
      if (ctx?.previous) qc.setQueryData(["home"], ctx.previous);
      toast(e instanceof Error ? e.message : "Request failed");
    },
    onSettled: invalidate,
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
  const queueAll = useMutation({
    mutationFn: (portal: string) => apiSend<{ queued: number }>("POST", `/api/portals/${portal}/queue-ready`),
    onSuccess: (r, portal) => {
      qc.invalidateQueries({ queryKey: ["review"] });
      qc.invalidateQueries({ queryKey: ["applications"] });
      toast(r.queued ? `Queued ${r.queued} ${portalName(portal)} jobs — they go out within the daily cap and active hours` : "Nothing left to queue");
    },
    onSettled: invalidate,
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const skipFailed = useMutation({
    mutationFn: (id: number) => apiSend<ApplicationCard>("POST", `/api/applications/${id}/skip`),
    onSuccess: (_b, id) => {
      qc.invalidateQueries({ queryKey: ["review"] });
      qc.invalidateQueries({ queryKey: ["applications"] });
      qc.invalidateQueries({ queryKey: ["application", String(id)] });
      toast("Skipped");
    },
    onSettled: invalidate,
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const skipAll = useMutation({
    mutationFn: (status: "failed" | "needs_answer") =>
      apiSend<{ skipped: number }>("POST", "/api/applications/skip-all", { status }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["review"] });
      qc.invalidateQueries({ queryKey: ["applications"] });
      toast(r.skipped ? `Skipped ${r.skipped} job${r.skipped === 1 ? "" : "s"}` : "Nothing left to skip");
    },
    onSettled: invalidate,
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const confirmSkipAll = (status: "failed" | "needs_answer", n: number) => {
    const jobs = `job${n === 1 ? "" : "s"}`;
    const what = status === "failed" ? `${n} failed ${jobs}` : `${n} ${jobs} waiting for your answers`;
    if (window.confirm(`Skip all ${what}? They move to Skipped and are not applied to.`)) {
      skipAll.mutate(status);
    }
  };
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

  // A failed poll keeps the last good dashboard on screen; only a first load that fails shows the error.
  if (isError && !data) {
    return (
      <div className="screen">
        <ErrorState title="Couldn't load Home" message={error instanceof Error ? error.message : undefined} onRetry={() => refetch()} />
      </div>
    );
  }
  if (!data) return <div className="screen"><Skeleton block lines={4} /></div>;
  const { today, worker, needs_you } = data;
  const pipeline = { ...ZERO_PIPELINE, ...data.pipeline };
  const upcoming = data.upcoming ?? [];
  // Every source gets a card. The cap counts the apply portals only; LinkedIn is both scanned by Apify and applied by Easy Apply.
  const applyPortals = worker.portals.filter((p) => isApplyPortal(p.portal));
  const appliedToday = applyPortals.reduce((n, p) => n + p.applied_today, 0);
  const dailyCap = applyPortals.reduce((n, p) => n + p.daily_apply_cap, 0);
  const loggedOut = worker.portals.filter((p) => p.health === "needs_login");
  const needsToken = worker.portals.filter((p) => p.health === "needs_token");
  const needCount = needs_you.length + loggedOut.length + needsToken.length;
  const name = data.owner_name?.trim() || "";
  const status = worker.paused ? "Paused" : worker.portals.some((p) => p.scanning || p.portal in watch) ? "Scanning" : "Running";
  const m = data.metrics;
  const series = data.series;
  return (
    <div className="screen home">
      <header className="home-head">
        <div className="main">
          <h2 className="t-title">{greeting()}{name ? `, ${name}` : ""}</h2>
          <p className="t-meta sub">Your next career opportunity is closer than you think.</p>
          <div className="t-meta conn">
            <span className={`status-pill ${status.toLowerCase()}`}>
              {status === "Scanning" ? <span className="spin-ring" aria-hidden="true" /> : <span className={`dot ${worker.paused ? "warn" : "ok pulse"}`} aria-hidden="true" />}
              {status}
            </span>
            <span>{data.last_synced_at ? `Last synced ${relativeTime(data.last_synced_at)} ago` : "Not synced yet"}</span>
          </div>
        </div>
        <div className="bell-wrap" ref={bellRef}>
          <button
            type="button"
            className="icon-btn bell"
            aria-label={needCount > 0 ? `${needCount} need you` : "Nothing needs you"}
            aria-expanded={bellOpen}
            aria-haspopup="true"
            onClick={() => setBellOpen((o) => !o)}
          >
            <Bell size={20} aria-hidden="true" />
            {needCount > 0 && <span className="badge" aria-hidden="true">{needCount}</span>}
          </button>
          {bellOpen && (
            <div className="bell-pop" role="menu" aria-label="Needs you">
              <div className="bell-pop-h">Needs you</div>
              {needCount === 0 && <p className="bell-empty">All caught up — nothing needs you.</p>}
              {loggedOut.map((p) => (
                <button key={`login-${p.portal}`} type="button" role="menuitem" className="bell-item"
                  onClick={() => { setBellOpen(false); needsRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" }); }}>
                  <span className="chip c-bad">Logged out</span>
                  <span className="bell-t">{portalName(p.portal)}</span>
                </button>
              ))}
              {needsToken.map((p) => (
                <Link key={`token-${p.portal}`} role="menuitem" className="bell-item" to="/profile" onClick={() => setBellOpen(false)}>
                  <span className="chip c-warn">Apify token</span>
                  <span className="bell-t">{portalName(p.portal)}</span>
                </Link>
              ))}
              {needs_you.map((c) => (
                <Link key={c.id} role="menuitem" className="bell-item" to={`/job/${c.id}`} onClick={() => setBellOpen(false)}>
                  <span className={`chip ${c.status === "failed" ? "c-bad" : "c-acc"}`}>{c.status === "failed" ? "Failed" : "Needs answer"}</span>
                  <span className="bell-t">{c.job.title}<span className="bell-s">{c.job.company}</span></span>
                </Link>
              ))}
            </div>
          )}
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

      <Section title="Needs you" className="span2" ref={needsRef}>
        {needs_you.length === 0 && loggedOut.length === 0 && needsToken.length === 0 ? (
          <div className="card empty">
            <span className="tick" aria-hidden="true">✓</span>
            <div>
              <div className="t">All caught up</div>
              <div className="xs muted">Nothing needs you right now.</div>
            </div>
          </div>
        ) : (
          <>
          <NeedsBulk counts={data.needs_counts} busy={skipAll.isPending} onSkipAll={confirmSkipAll} />
          <div className="strip">
            {loggedOut.map((p) => (
              <NeedCard
                key={`login-${p.portal}`}
                chip="Logged out"
                title={portalName(p.portal)}
                sub={p.portal === "linkedin" ? LINKEDIN_LOGIN_MESSAGE : "Needs you to sign in: tap Sign in"}
                why={p.portal === "linkedin" ? "Easy Apply waits until you do; job discovery keeps running." : "Scans and applies wait until you do."}
                action={
                  <>
                    <SignInButton portal={p.portal} />
                    <button type="button" className="btn sec" disabled={loginOk.isPending} onClick={() => loginOk.mutate(p.portal)}>
                      I've logged in again
                    </button>
                  </>
                }
              />
            ))}
            {needsToken.map((p) => (
              <NeedCard
                key={`token-${p.portal}`}
                chip="Apify token"
                title={`${portalName(p.portal)} — ${p.last_error || "Apify token missing or invalid"}`}
                sub="Jobs from this source are paused"
                why="Add or replace the token under Profile → Job sites → Apify."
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
                  action={<FailedAction card={c} retrying={retry.isPending && retry.variables === c.id} onRetry={() => retry.mutate(c.id)}
                    skipping={skipFailed.isPending && skipFailed.variables === c.id} onSkip={() => skipFailed.mutate(c.id)} />}
                />
              ) : (
                <NeedCard
                  key={c.id}
                  chip="Needs answer"
                  title={c.job.title}
                  sub={c.job.company}
                  why={questionsText(c.pending_questions.length)}
                  action={
                    <span className="need-acts">
                      <Link className="btn sec" to={`/job/${c.id}`}>Answer</Link>
                      <button type="button" className="btn ter" aria-label={`Skip ${c.job.title}`}
                        disabled={skipFailed.isPending && skipFailed.variables === c.id} onClick={() => skipFailed.mutate(c.id)}>Skip</button>
                    </span>
                  }
                />
              ),
            )}
          </div>
          </>
        )}
      </Section>

      <InboxSignals />

      <Section title="Overview" className="span2">
        <div className="metrics">
          <MetricCard icon={BriefcaseBusiness} label="Total applications" value={m?.total_applied} changeText={m?.applied_7d != null ? `+${m.applied_7d} this week` : undefined} series={series?.applied} />
          <MetricCard icon={Sparkles} label="New matches (7d)" value={m?.matches_7d} pct={pctChange(m?.matches_7d, m?.prev.matches_7d)} series={series?.matches} />
          <MetricCard icon={MessageSquareReply} label="Recruiter replies (7d)" value={m?.replies_7d} pct={pctChange(m?.replies_7d, m?.prev.replies_7d)} series={series?.replies} />
          <MetricCard icon={CalendarCheck} label="Interviews" value={m?.interviews} pct={pctChange(m?.interviews_7d, m?.prev.interviews_7d)} series={series?.interviews} />
        </div>
      </Section>

      <Section title="Pipeline" className="span2">
        <PipelineBar counts={pipeline} />
      </Section>

      <Section title="Automation" className="span2">
        <AutomationOverview
          status={status}
          scanned={today.scanned}
          matched={today.matched}
          applied={appliedToday}
          mailsSent={today.mails_sent}
          cap={dailyCap}
          nextScan={nextScanShort(worker.portals)}
          lastSynced={data.last_synced_at}
        />
        <Carousel className="sources">
          {worker.portals.map((p) => (
            <SourceCard
              key={p.portal}
              p={p}
              globalPaused={worker.paused}
              scanning={p.scanning || p.portal in watch || (scan.isPending && scan.variables === p.portal)}
              onScan={() => scan.mutate(p.portal)}
              onTogglePause={() => sourcePause.mutate({ portal: p.portal, paused: resumable(p) })}
              toggling={sourcePause.isPending && sourcePause.variables?.portal === p.portal}
              onQueueAll={() => queueAll.mutate(p.portal)}
              queueing={queueAll.isPending && queueAll.variables === p.portal}
            />
          ))}
          {worker.portals.length === 0 && <div className="muted sm">No portals yet</div>}
        </Carousel>
      </Section>

      {upcoming.length > 0 && (
        <Section title="Upcoming" collapseKey="home.upcoming">
          <ul className="upcoming">
            {upcoming.map((u) => (
              <li key={u.app_id}>
                <Link className="card row" to={`/job/${u.app_id}`}>
                  <div className="main">
                    <div className="t">{u.company}</div>
                    <div className="t-meta">{u.title}</div>
                    {u.note && <div className="t-meta">{u.note}</div>}
                  </div>
                  <time className="t-meta" dateTime={u.interview_at}>{formatLocal(u.interview_at)}</time>
                </Link>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Live activity" collapseKey="home.activity">
        <ActivityFeed />
      </Section>

      <Section title="Recommended jobs">
        <RecommendedJobs />
      </Section>
    </div>
  );
}
