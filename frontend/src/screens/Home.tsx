import { useEffect, useId, useRef, useState, type ReactNode, type Ref } from "react";
import { Bell, ChevronDown, BriefcaseBusiness, CalendarCheck, MessageSquareReply, Sparkles } from "lucide-react";
import { Skeleton } from "../components/Skeleton";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiGet, apiSend } from "../api/client";
import { appliesHere, applyKind, isChallengeFailure } from "../api/apply";
import { SIGN_IN_PORTALS, SignInButton } from "../components/SignInButton";
import { LINKEDIN_LOGIN_MESSAGE, formatLocal, isApplyPortal, linkLabel, relativeTime } from "../api/format";
import { freshHome, queuedMessage } from "../api/queued";
import type { ApplicationCard, Home as HomeData, InboxSignal, PipelineStatus, PortalHealth, PortalMessage } from "../api/types";
import { ActivityFeed } from "../components/ActivityFeed";
import { ErrorState } from "../components/ErrorState";
import { AutomationOverview, nextScanShort } from "../components/AutomationOverview";
import { MetricCard, pctChange } from "../components/MetricCard";
import { PipelineBar } from "../components/PipelineBar";
import { RecommendedJobs } from "../components/RecommendedJobs";
import { Carousel } from "../components/Carousel";
import { SourceCard, loginText, portalName, statusOf, resumable } from "../components/SourceCard";
import { postingUrl } from "../components/JobCard";
import { hasQuestions, needsLabel, needsWhy } from "../components/needs";
import { useCollapseExit } from "../components/useCollapseExit";
import { useToast } from "../components/ToastHost";
import { setupLeft, useSetupSteps } from "../api/setup";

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
    <a className="btn pri" href={posting} target="_blank" rel="noopener noreferrer">Open</a>
  ) : appliesHere(card) && !challenge ? (
    <button type="button" className="btn pri" disabled={retrying} onClick={onRetry}>Retry</button>
  ) : (
    <Link className="btn pri" to={`/job/${card.id}`}>Open</Link>
  );
  return (
    <span className="need-acts">
      {main}
      <button type="button" className="btn ter" aria-label={`Skip ${card.job.title}`} disabled={skipping} onClick={onSkip}>Skip</button>
    </span>
  );
}

/** What a row in Needs you (or an email row) is about: its rail and tag colour. */
type Tone = "needs" | "failed" | "reply" | "idle";

/** One row of Needs you or of the emails list: a status rail on the left, a tag, the job, why, and what to do. */
function NeedCard({ tone = "needs", login, chip, title, sub, why, action }: { tone?: Tone; login?: boolean; chip: string; title: string; sub: string; why: string; action: ReactNode }) {
  return (
    <li className={`need rail-${tone}${login ? " need-login" : ""}`}>
      <span className={`tag t-${tone}`}>{chip}</span>
      <div className="t">{title}</div>
      <div className="sub">{sub}</div>
      <div className="why">{why}</div>
      {action}
    </li>
  );
}

type Tick = "go" | "stop" | "sig" | "empty";

const startOfToday = () => {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d.getTime();
};

/** One mark per application today on this site: sent (go), failed (stop) or waiting for the owner (signal), then
 * the empty slots left under the daily cap. Sent comes from the portal's count; failed and waiting from the
 * Needs you cards touched today, so a site's run can be longer than its cap. */
export function siteTicks(p: PortalHealth, cards: ApplicationCard[], since = startOfToday()): Tick[] {
  const today = cards.filter((c) => c.job.portal === p.portal && Date.parse(c.updated_at) >= since);
  const stop = today.filter((c) => c.status === "failed").length;
  const sig = today.length - stop;
  const filled = p.applied_today + stop + sig;
  const empty = Math.max(0, p.daily_apply_cap - filled);
  return [
    ...Array<Tick>(p.applied_today).fill("go"),
    ...Array<Tick>(stop).fill("stop"),
    ...Array<Tick>(sig).fill("sig"),
    ...Array<Tick>(empty).fill("empty"),
  ];
}

/** A site's state in two or three words, coloured only when it needs the owner or stopped. */
function siteState(p: PortalHealth, paused: boolean): { text: string; tone: string } {
  if (p.health === "needs_login") return { text: "Sign in needed", tone: "sig" };
  if (p.health === "needs_token") return { text: "Token needed", tone: "sig" };
  if (p.health === "error") return { text: "Stopped", tone: "stop" };
  if (p.health === "offline") return { text: "No internet", tone: "" };
  if (paused || p.paused || p.health === "paused") return { text: "Paused", tone: "" };
  if (p.applying) return { text: "Applying now", tone: "go" };
  if (p.scanning) return { text: "Scanning", tone: "" };
  if (p.queued > 0) return { text: `${p.queued} in line`, tone: "" };
  if (p.daily_apply_cap > 0 && p.applied_today >= p.daily_apply_cap) return { text: "Done for today", tone: "" };
  return { text: "Waiting", tone: "" };
}

/** The dot beside a site's name: emerald while it runs (pulsing when busy), amber while it waits, rose when it needs the
 * owner or stopped, zinc when paused. */
function siteDot(p: PortalHealth, paused: boolean): string {
  if (p.health === "needs_login" || p.health === "needs_token" || p.health === "error") return "bad";
  if (paused || p.paused || p.health === "paused" || p.health === "offline") return "off";
  if (p.applying || p.scanning) return "ok live";
  if (p.queued > 0) return "ok";
  return "warn";
}

/** Jobs sent today on this site: JobiFy's own (the daily cap counts only those) and the ones the owner marked as applied. */
const sentToday = (p: PortalHealth) => p.applied_today + (p.applied_by_owner ?? 0);

/** The dispatch board: one line per job site with its state, today's count against the daily cap and a thin bar for
 * it; the finders (no applies) say how many new jobs they found. The bars grow in once when Home opens. */
function DispatchBoard({ portals, cards, paused, labelledBy }: { portals: PortalHealth[]; cards: ApplicationCard[]; paused: boolean; labelledBy: string }) {
  const apply = portals.filter((p) => isApplyPortal(p.portal));
  const finders = portals.filter((p) => !isApplyPortal(p.portal));
  return (
    <section className="board span2" aria-labelledby={labelledBy}>
      <ul className="bd-rows">
        {apply.map((p) => {
          const ticks = siteTicks(p, cards);
          const name = portalName(p.portal);
          const st = siteState(p, paused);
          const dot = siteDot(p, paused);
          const stop = ticks.filter((t) => t === "stop").length;
          const sig = ticks.filter((t) => t === "sig").length;
          const pct = p.daily_apply_cap > 0 ? Math.min(100, Math.round((p.applied_today / p.daily_apply_cap) * 100)) : 0;
          return (
            <li key={p.portal} className="bd-row">
              <span className={`bd-dot ${dot}`} aria-hidden="true" />
              <span className="bd-site">{name}</span>
              <span className={`bd-st ${st.tone}`}>{st.text}</span>
              <span className="bd-n" aria-hidden="true">{sentToday(p)}/{p.daily_apply_cap}</span>
              <span className={`bd-bar ${dot.split(" ")[0]}`} aria-hidden="true"><i style={{ width: `${pct}%` }} /></span>
              <span className="sr-only">
                {`${name}: ${sentToday(p)} sent${p.applied_by_owner ? ` (${p.applied_by_owner} by you)` : ""}${stop ? `, ${stop} failed` : ""}${sig ? `, ${sig} waiting for you` : ""}, cap ${p.daily_apply_cap} a day.`}
              </span>
            </li>
          );
        })}
        {finders.map((p) => {
          const st = siteState(p, paused);
          const found = p.funnel?.new ?? p.last_new;
          return (
            <li key={p.portal} className="bd-row finder">
              <span className={`bd-dot ${siteDot(p, paused)}`} aria-hidden="true" />
              <span className="bd-site">{portalName(p.portal)}</span>
              <span className={`bd-st ${st.tone}`}>{st.text}</span>
              <span className="bd-find">{`${found} new today${p.applied_by_owner ? ` · ${p.applied_by_owner} applied` : ""}`}</span>
            </li>
          );
        })}
      </ul>
    </section>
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
          Skip all that need you ({needs})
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
  const collapse = useCollapseExit<HTMLUListElement>();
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
      <ul className="row-list need-list" ref={collapse}>
        {list.map((s) => s.kind === "outreach" ? (
          <NeedCard
            key={s.id}
            tone="reply"
            chip={SIGNAL_CHIP.outreach}
            title={s.title}
            sub={`${s.company}${s.sender ? ` · from ${s.sender}` : ""}`}
            why={`“${s.evidence}”`}
            action={
              <div className="btns">
                <button type="button" className="btn pri" disabled={busy} onClick={() => track.mutate(s.id)}>Add to Tracker</button>
                <button type="button" className="btn ter" disabled={busy} onClick={() => ignore.mutate(s.id)}>Dismiss</button>
              </div>
            }
          />
        ) : (
          <NeedCard
            key={s.id}
            tone={s.kind === "rejection" ? "idle" : "reply"}
            chip={SIGNAL_CHIP[s.kind] ?? "Email"}
            title={s.title}
            sub={`${s.company} · email: ${s.subject}`}
            why={`“${s.evidence}”`}
            action={
              <div className="btns">
                <button type="button" className="btn pri" disabled={busy} onClick={() => accept.mutate(s.id)}>
                  {s.mark_as ? MARK_LABEL[s.mark_as] : "Mark"}
                </button>
                <button type="button" className="btn ter" disabled={busy} onClick={() => dismiss.mutate(s.id)}>
                  Not right
                </button>
              </div>
            }
          />
        ))}
      </ul>
    </Section>
  );
}

const SITE_NAME: Record<string, string> = { instahyre: "Instahyre", naukri: "Naukri" };

/** Naukri's recruiter messages arrive by email: the button opens the email, not the site. */
const openLabel = (m: PortalMessage, site: string) =>
  m.url.startsWith("https://mail.google.com/") ? "Open email" : `Open on ${site}`;

const clip = (t: string, n = 220) => (t.length > n ? `${t.slice(0, n - 1).trimEnd()}…` : t);

/** New recruiter messages: Instahyre's inbox, and Naukri's recruiter emails. Read only: the app never replies. */
function RecruiterMessages() {
  const qc = useQueryClient();
  const collapse = useCollapseExit<HTMLUListElement>();
  const messages = useQuery({ queryKey: ["messages"], queryFn: () => apiGet<PortalMessage[]>("/api/messages"), retry: false });
  const done = useMutation({
    mutationFn: (id: number) => apiSend("POST", `/api/messages/${id}/done`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["messages"] }),
  });
  const list = messages.data ?? [];
  if (list.length === 0) return null;
  return (
    <Section title="Messages from recruiters" className="span2">
      <ul className="row-list need-list" ref={collapse}>
        {list.map((m) => {
          const site = SITE_NAME[m.portal] ?? m.portal;
          const form = m.links.some((l) => /\/questionnaire\//i.test(l.url) || l.text === "Open form");
          return (
            <NeedCard
              key={m.id}
              tone="reply"
              chip={form ? (m.portal === "instahyre" ? "Questionnaire" : "Form to fill") : `${site} message`}
              title={m.job_title || m.subject || "Message"}
              sub={[m.company, site, m.sender && `from ${m.sender}`].filter(Boolean).join(" · ")}
              why={`“${clip(m.text)}”`}
              action={
                <div className="btns">
                  {m.links.slice(0, 2).map((l, i) => (
                    <a key={l.url} className={`btn ${i === 0 ? "pri" : "sec"}`} href={l.url} target="_blank" rel="noopener noreferrer">
                      {linkLabel(l)}
                    </a>
                  ))}
                  <a className={`btn ${m.links.length ? "sec" : "pri"}`} href={m.url} target="_blank" rel="noopener noreferrer">
                    {openLabel(m, site)}
                  </a>
                  <button type="button" className="btn ter" disabled={done.isPending} onClick={() => done.mutate(m.id)}>Done</button>
                </div>
              }
            />
          );
        })}
      </ul>
    </Section>
  );
}

const ZERO_PIPELINE: Record<PipelineStatus, number> = { applied: 0, interview: 0, offer: 0, rejected: 0 };

export default function Home() {
  const qc = useQueryClient();
  const collapse = useCollapseExit<HTMLUListElement>();
  const { show } = useToast();
  const toast = (text: string) => show({ text });
  const needsRef = useRef<HTMLElement>(null);
  const boardId = useId();
  const bellRef = useRef<HTMLDivElement>(null);
  const [bellOpen, setBellOpen] = useState(false);
  const setup = useSetupSteps();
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
    const what = status === "failed" ? `${n} failed ${jobs}` : `${n} ${jobs} waiting for you`;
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
  const sent = worker.portals.reduce((n, p) => n + sentToday(p), 0); // the sum of the sites' rows
  // JobiFy's own, as the caps count them
  const appliedToday = applyPortals.reduce((n, p) => n + p.applied_today, 0);
  const dailyCap = applyPortals.reduce((n, p) => n + p.daily_apply_cap, 0);
  const readyToSend = applyPortals.reduce((n, p) => n + (p.queued || 0), 0); // real jobs waiting, not room under the caps
  const loggedOut = worker.portals.filter((p) => p.health === "needs_login");
  const needsToken = worker.portals.filter((p) => p.health === "needs_token");
  const needCount = needs_you.length + loggedOut.length + needsToken.length;
  const name = data.owner_name?.trim() || "";
  const status = worker.paused ? "Paused" : worker.portals.some((p) => p.scanning || p.portal in watch) ? "Scanning" : "Running";
  const m = data.metrics;
  const series = data.series;
  const needLine = needCount === 0 ? "Nothing needs you." : `${needCount} need${needCount === 1 ? "s" : ""} you.`;
  return (
    <div className="screen home">
      <header className="home-head">
        {data.takeover && (
          <Link className="to-open" to={`/takeover/${data.takeover.id}`}>
            <span className="main"><b>Take over is open</b><span className="xs muted">{data.takeover.title} · {data.takeover.company}</span></span>
            <span className="fold-act" aria-hidden="true">Continue</span>
          </Link>
        )}
        {setup.data?.pin && setupLeft(setup.data) > 0 && (
          <Link className="to-open" to="/setup">
            <span className="main"><b>Finish setting up</b><span className="xs muted">{setupLeft(setup.data) === 1 ? "1 step" : `${setupLeft(setup.data)} steps`} left before JobiFy can find jobs</span></span>
            <span className="fold-act" aria-hidden="true">Continue</span>
          </Link>
        )}
        <div className="top">
          <h2 className="t-title">{greeting()}{name ? `, ${name}` : ""}</h2>
          <span className={`status-pill ${status.toLowerCase()}`}>
            <span className={`dot ${worker.paused ? "warn" : "ok"}${status === "Scanning" ? " live" : ""}`} aria-hidden="true" />
            {status}
          </span>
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
                    <span className="tag t-needs">Logged out</span>
                    <span className="bell-t">{portalName(p.portal)}</span>
                  </button>
                ))}
                {needsToken.map((p) => (
                  <Link key={`token-${p.portal}`} role="menuitem" className="bell-item" to="/profile" onClick={() => setBellOpen(false)}>
                    <span className="tag t-needs">Apify token</span>
                    <span className="bell-t">{portalName(p.portal)}</span>
                  </Link>
                ))}
                {needs_you.map((c) => (
                  <Link key={c.id} role="menuitem" className="bell-item" to={`/job/${c.id}`} onClick={() => setBellOpen(false)}>
                    <span className={`tag ${c.status === "failed" ? "t-failed" : "t-needs"}`}>{c.status === "failed" ? "Failed" : needsLabel(c)}</span>
                    <span className="bell-t">{c.job.title}<span className="bell-s">{c.job.company}</span></span>
                  </Link>
                ))}
              </div>
            )}
          </div>
          <button
            className={`pill ${worker.paused ? "pri" : "sec"}`}
            type="button"
            onClick={() => pauseToggle.mutate(worker.paused)}
            disabled={pauseToggle.isPending}
          >
            {worker.paused ? "Resume" : "Pause"}
          </button>
        </div>
        <p className="bd-head" id={boardId}><span>{sent} sent today.</span> <span className="muted">{needLine}</span></p>
        <ul className="tele" aria-label="Today">
          <li><b>{sent}</b><span>Sent</span>
            <small>{data.today.matched != null ? `of ${data.today.matched} matched` : "today"}</small></li>
          <li className="acc"><b>{readyToSend}</b><span>Ready</span><small>queued to send</small></li>
          <li className="ok"><b>{data.today.replies}</b><span>Replies</span><small>today</small></li>
          <li className={needCount ? "warn" : undefined}>
            <button type="button" className="tele-btn" disabled={!needCount}
              onClick={() => needsRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" })}>
              <b>{needCount}</b><span>Needs you</span><small>{needCount ? "tap to see" : "all clear"}</small>
            </button>
          </li>
        </ul>
        <div className="sec-row">
          <span className="sec-label" aria-hidden="true">Dispatch board</span>
          <span className="sec-aside">{data.last_synced_at ? `Last synced ${relativeTime(data.last_synced_at)} ago` : "Not synced yet"}</span>
        </div>
      </header>

      <DispatchBoard portals={worker.portals} cards={needs_you} paused={worker.paused} labelledBy={boardId} />

      <Section title="Needs you" className="span2 needs-sec" ref={needsRef}>
        {needs_you.length === 0 && loggedOut.length === 0 && needsToken.length === 0 ? (
          <div className="empty caught rail-sent">
            <div className="t">All caught up</div>
            <div className="sub">Nothing needs you right now.</div>
          </div>
        ) : (
          <>
          <ul className="row-list need-list" ref={collapse}>
            {loggedOut.map((p) => (
              <NeedCard
                key={`login-${p.portal}`}
                login
                chip="Logged out"
                title={portalName(p.portal)}
                sub={p.portal === "linkedin" ? LINKEDIN_LOGIN_MESSAGE : "Needs you to sign in: tap Sign in"}
                why={p.portal === "linkedin" ? "Easy Apply waits until you do; job discovery keeps running." : "Scans and applies wait until you do."}
                action={
                  <>
                    <SignInButton portal={p.portal} />
                    {/* One filled button per row: Sign in when the phone can do it, else this. */}
                    <button type="button" className={SIGN_IN_PORTALS.includes(p.portal) ? "btn ter" : "btn pri"} disabled={loginOk.isPending} onClick={() => loginOk.mutate(p.portal)}>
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
                action={<Link className="btn pri" to="/profile">Add token</Link>}
              />
            ))}
            {needs_you.map((c) =>
              c.status === "failed" ? (
                <NeedCard
                  key={c.id}
                  tone="failed"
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
                  chip={needsLabel(c)}
                  title={c.job.title}
                  sub={c.job.company}
                  why={needsWhy(c)}
                  action={
                    <span className="need-acts">
                      {hasQuestions(c) || applyKind(c) === "invite" ? (
                        <Link className="btn pri" to={`/job/${c.id}`}>{hasQuestions(c) ? "Answer" : "Open"}</Link>
                      ) : (
                        <>
                          <button type="button" className="btn pri" aria-label={`Apply again to ${c.job.title}`}
                            disabled={retry.isPending && retry.variables === c.id} onClick={() => retry.mutate(c.id)}>Apply again</button>
                          <Link className="btn sec" to={`/job/${c.id}`}>Open</Link>
                        </>
                      )}
                      <button type="button" className="btn ter" aria-label={`Skip ${c.job.title}`}
                        disabled={skipFailed.isPending && skipFailed.variables === c.id} onClick={() => skipFailed.mutate(c.id)}>Skip</button>
                    </span>
                  }
                />
              ),
            )}
          </ul>
          <NeedsBulk counts={data.needs_counts} busy={skipAll.isPending} onSkipAll={confirmSkipAll} />
          </>
        )}
      </Section>

      <RecruiterMessages />
      <InboxSignals />

      {upcoming.length > 0 && (
        <Section title="Upcoming" className="span2" collapseKey="home.upcoming">
          <ul className="row-list upcoming">
            {upcoming.map((u) => (
              <li key={u.app_id}>
                <Link className="row-item rail-interview" to={`/job/${u.app_id}`}>
                  <div className="main">
                    <div className="co">{u.company}</div>
                    <div className="sub">{u.title}</div>
                    {u.note && <div className="sub">{u.note}</div>}
                  </div>
                  <time className="end" dateTime={u.interview_at}>{formatLocal(u.interview_at)}</time>
                </Link>
              </li>
            ))}
          </ul>
        </Section>
      )}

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

      <Section title="Live activity" collapseKey="home.activity">
        <ActivityFeed />
      </Section>

      <Section title="Recommended jobs">
        <RecommendedJobs />
      </Section>
    </div>
  );
}
