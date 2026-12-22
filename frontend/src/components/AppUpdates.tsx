import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiSend } from "../api/client";
import { relativeTime } from "../api/format";
import { Sheet } from "./Sheet";

export interface UpdateChange { version: string; date: string; body: string }
export interface UpdateState { phase: string; message: string; from_version?: string; to_version?: string }
export interface UpdateStatus {
  current_version: string | null;
  mode: "git" | "unlinked" | "nogit" | "direct" | "zip" | "app";
  branch: string | null;
  latest_version: string | null;
  behind: number;
  available: boolean;
  changes: UpdateChange[];
  dirty: string[];
  last_checked: string | null;
  check_error: string | null;
  can_update: boolean;
  blocked: string | null;
  state: UpdateState | null;
  busy: boolean;
}

const ACTIVE = new Set(["starting", "fetching", "backup", "pulling", "installing", "building", "restarting", "checking", "rolling_back"]);

/** The update status, shared by the Profile row and the dot on the Profile tab. Checked hourly, cheaply (no fetch). */
export function useUpdateStatus() {
  return useQuery({
    queryKey: ["update"],
    queryFn: () => apiGet<UpdateStatus>("/api/update"),
    staleTime: 30 * 60_000,
    refetchInterval: 60 * 60_000,
    retry: false,
  }).data;
}

/** Changelog text as short lines: section headings dropped, bullets kept. */
const lines = (body: string) =>
  body.split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#")).map((l) => l.replace(/^[-*]\s+/, ""));

/** Wait for the restarted server: it answers /api/health with the new version, then the page reloads onto it. */
async function healthVersion(): Promise<string | null> {
  try {
    const r = await fetch("/api/health", { cache: "no-store" });
    return r.ok ? ((await r.json()) as { version?: string }).version ?? null : null;
  } catch {
    return null;
  }
}

/** Profile › App: the version, what's new, Check now and Update & restart. */
const MODE_TEXT: Record<Exclude<UpdateStatus["mode"], "git">, string> = {
  unlinked: "not linked to GitHub yet", nogit: "Git not found", direct: "updated directly", zip: "installed from a ZIP", app: "installed app",
};

export function AppUpdates() {
  const qc = useQueryClient();
  const s = useUpdateStatus();
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [live, setLive] = useState<UpdateState | null>(null); // progress while the update runs
  const target = useRef<string | null>(null);

  const check = useMutation({
    mutationFn: () => apiSend<UpdateStatus>("POST", "/api/update/check"),
    onSuccess: (d) => qc.setQueryData(["update"], d),
  });
  const start = useMutation({
    mutationFn: () => apiSend<UpdateState>("POST", "/api/update/start"),
    onSuccess: (st) => { setConfirm(false); target.current = st.to_version ?? s?.latest_version ?? null; setLive(st); },
  });

  // While an update runs: read its progress; once the server is down, watch /api/health for the new version.
  const current = live ?? s?.state ?? null; // also picks up an update started on another device
  const running = !!current && ACTIVE.has(current.phase);
  useEffect(() => {
    if (!running) return;
    let stop = false;
    const tick = async () => {
      if (stop) return;
      try {
        const d = await apiGet<UpdateStatus>("/api/update");
        if (d.state) setLive(d.state);
        if (d.state && !ACTIVE.has(d.state.phase)) {
          qc.setQueryData(["update"], d);
          if (d.state.phase === "done") setTimeout(() => window.location.reload(), 1500); // load the new screens
          return;
        }
      } catch {
        const v = await healthVersion();
        if (v && target.current && v === target.current) {
          setLive({ phase: "done", message: `Updated to ${v}.` });
          setTimeout(() => window.location.reload(), 1500);
          return;
        }
        setLive((p) => (p && ACTIVE.has(p.phase) ? { ...p, phase: "restarting", message: "Restarting JobiFy" } : p));
      }
      if (!stop) setTimeout(tick, 2000);
    };
    const t = setTimeout(tick, 1500);
    return () => { stop = true; clearTimeout(t); };
  }, [running, qc]);

  if (!s) return null;
  if (s.mode === "app") {
    return (
      <a className="row set" href="https://github.com/As-anonymus/JobiFy/releases/tag/installer" target="_blank" rel="noopener noreferrer">
        <div className="main">
          <div className="t">App updates</div>
          <div className="xs muted">v{s.current_version} · quit JobiFy, then install the newest one from the download page. Your data stays.</div>
        </div>
        <span className="chev" aria-hidden="true">›</span>
      </a>
    );
  }
  const st = live ?? (s.state && s.state.phase !== "done" ? s.state : null);
  const meta = s.mode !== "git"
    ? `v${s.current_version} · ${MODE_TEXT[s.mode]}`
    : s.available
      ? `v${s.latest_version} is ready · you have v${s.current_version}`
      : `Up to date (v${s.current_version})${s.last_checked ? ` · checked ${relativeTime(s.last_checked)} ago` : ""}`;

  return (
    <>
      <details className="fold upd" open={open || running} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
        <summary className="set">
          <div className="main">
            <div className="t">App updates {s.available && <span className="upd-dot" aria-label="Update available" />}</div>
            <div className="xs muted">{meta}</div>
          </div>
          <span className="fold-act" aria-hidden="true">{s.available ? "Update" : "Open"}</span>
        </summary>
        <div className="fold-body">
          {st && (
            <div className={`upd-state ${ACTIVE.has(st.phase) ? "run" : st.phase === "done" ? "ok" : "bad"}`} role="status" aria-live="polite">
              {ACTIVE.has(st.phase) && <span className="spinner" aria-hidden="true" />}
              <span>{st.message}</span>
            </div>
          )}
          {s.available && s.changes.length > 0 && (
            <ul className="upd-changes" aria-label="What's new">
              {s.changes.map((c) => (
                <li key={c.version}>
                  <div className="upd-v">v{c.version}{c.date && <span className="muted"> · {c.date}</span>}</div>
                  <ul>{lines(c.body).map((l, i) => <li key={i}>{l}</li>)}</ul>
                </li>
              ))}
            </ul>
          )}
          {s.blocked && s.mode === "git" && !running && <p className="xs muted upd-why">{s.blocked}</p>}
          {s.blocked && s.mode !== "git" && <p className="xs muted upd-why">{s.blocked}</p>}
          {s.dirty.length > 0 && <p className="xs muted">Edited: {s.dirty.join(", ")}</p>}
          {s.check_error && <p className="xs bad-text">{s.check_error}</p>}
          {(s.mode === "git" || s.mode === "unlinked") && !running && (
            <div className="btns">
              {s.available && (
                <button type="button" className="btn pri" disabled={!s.can_update} onClick={() => setConfirm(true)}>
                  Update & restart
                </button>
              )}
              <button type="button" className="btn sec" disabled={check.isPending} onClick={() => check.mutate()}>
                {check.isPending ? "Checking…" : "Check now"}
              </button>
            </div>
          )}
        </div>
      </details>
      <Sheet open={confirm} onClose={() => setConfirm(false)} title={`Update to v${s.latest_version}?`}>
        <p className="sm">
          JobiFy downloads the update, rebuilds and restarts. It takes a few minutes; new applications wait until
          it is back. Your data is backed up first, and if the new version doesn't start, it goes back to
          v{s.current_version} by itself.
        </p>
        {start.isError && <p className="xs bad-text" role="alert">{(start.error as Error).message}</p>}
        <div className="btns">
          <button type="button" className="btn pri" disabled={start.isPending} onClick={() => start.mutate()}>
            {start.isPending ? "Starting…" : "Update & restart"}
          </button>
          <button type="button" className="btn sec" onClick={() => setConfirm(false)}>Cancel</button>
        </div>
      </Sheet>
    </>
  );
}
