import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiGet, apiSend } from "../api/client";
import { lastScanLabel, nextScanLabel } from "../api/format";
import type { Home as HomeData, PortalHealth } from "../api/types";
import { useToast } from "../components/Toast";
import { logoColor } from "../components/JobCard";

const greeting = () => {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
};


function statusOf(p: PortalHealth, paused: boolean): { cls: string; text: string } {
  if (p.health === "needs_login") return { cls: "bad", text: `Log in to ${cap(p.portal)} on the Mac` };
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
  reason === "needs_login" ? `Log in to ${cap(portal)} on the Mac` : (SCAN_REASONS[reason] ?? reason);
const WATCH_GIVE_UP_MS = 60_000;

// A scan started from this phone: shown as Scanning… until the worker has been seen scanning and then idle.
type Watch = { since: number; seen: boolean; lastScan: string | null };

function PortalCard({ p, paused, onScan, scanning }: { p: PortalHealth; paused: boolean; onScan: () => void; scanning: boolean }) {
  const st = statusOf(p, paused);
  const pct = p.daily_apply_cap > 0 ? Math.min(100, Math.round((p.applied_today / p.daily_apply_cap) * 100)) : 0;
  return (
    <div className="card">
      <div className="mac">
        <span className={`dot ${st.cls}`} />
        <div style={{ flex: 1 }}>
          <b>{st.text}</b> <span className="muted sm">· {nextScanLabel([p])}</span>
        </div>
      </div>
      <div className="sm muted" style={{ marginTop: 8 }}>{lastScanLabel(p.last_scan_at)}</div>
      <div className="sm muted" style={{ marginTop: 8 }}>
        {cap(p.portal)} daily cap · {p.applied_today} / {p.daily_apply_cap}
      </div>
      <div className="bar">
        <i style={{ width: `${pct}%` }} />
      </div>
      {(p.queued > 0 || p.applying) && (
        <div className="sm muted" style={{ marginTop: 8 }}>
          {p.applying ? "Applying now · " : ""}{p.queued} queued{p.queue_wait ? ` · ${p.queue_wait}` : ""}
        </div>
      )}
      <div className="btns">
        <button className="btn" type="button" onClick={onScan} disabled={scanning}>
          {scanning ? "Scanning…" : "Scan now"}
        </button>
      </div>
    </div>
  );
}

export default function Home() {
  const qc = useQueryClient();
  const toast = useToast();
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
  if (!data) return <div className="screen"><p className="muted">Loading…</p></div>;
  const { today, worker, needs_you } = data;
  return (
    <div className="screen">
      <h2>{greeting()}</h2>
      <div className="hero">
        <div className="sub">Today</div>
        <div className="big">{today.applied} applied</div>
        <div className="stats">
          <div className="stat"><b>{today.mails_sent}</b><span>Mail sent</span></div>
          <div className="stat"><b>{today.needs_review}</b><span>Need review</span></div>
          <div className="stat"><b>{today.replies}</b><span>Replies</span></div>
        </div>
      </div>
      <h3>Mac worker</h3>
      <div className="btns" style={{ marginTop: 0, marginBottom: 10 }}>
        <button className="btn" type="button" onClick={() => pauseToggle.mutate(worker.paused)} disabled={pauseToggle.isPending}>
          {worker.paused ? "Resume" : "Pause"}
        </button>
      </div>
      {worker.portals.map((p) => (
        <PortalCard key={p.portal} p={p} paused={worker.paused} scanning={p.scanning || p.portal in watch || (scan.isPending && scan.variables === p.portal)} onScan={() => scan.mutate(p.portal)} />
      ))}
      <h3>Needs you</h3>
      <div className="card">
        {needs_you.length === 0 && <div className="muted sm">Nothing needs you right now.</div>}
        {needs_you.map((c) => (
          <div className="li" key={c.id}>
            <div className="logo" style={{ background: logoColor(c.job.company) }}>{c.job.company.charAt(0).toUpperCase()}</div>
            <div className="main">
              <div className="t">{c.job.title} · {c.job.company}</div>
              {c.status === "failed" ? <span className="chip c-bad">Failed</span> : <span className="chip c-warn">Needs review</span>}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
