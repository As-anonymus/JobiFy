import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiSend } from "../api/client";
import { relativeTime } from "../api/format";
import { useMachine } from "../api/machine";
import { Sheet } from "./Sheet";
import { useToast } from "./ToastHost";

export interface Backup { name: string; at: string; size_bytes: number; before_restore: boolean }
export interface BackupStatus {
  backups: Backup[];
  last_at: string | null;
  error: string;
  folder_error: string;
  stale: boolean;
  keep: number;
  folder: string | null;
}

const when = (iso: string) =>
  new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const size = (n: number) => `${(n / 1_000_000).toFixed(1)} MB`;

/** Profile › App: the daily backup, a second folder for it, and going back to an earlier day. */
export function Backups() {
  const qc = useQueryClient();
  const machine = useMachine();
  const { show } = useToast();
  const s = useQuery({ queryKey: ["backups"], queryFn: () => apiGet<BackupStatus>("/api/backups"), retry: false }).data;
  const [folder, setFolder] = useState<string | null>(null); // null = not edited
  const [chosen, setChosen] = useState<Backup | null>(null);
  const save = (d: BackupStatus) => qc.setQueryData(["backups"], d);

  const now = useMutation({
    mutationFn: () => apiSend<BackupStatus>("POST", "/api/backups"),
    onSuccess: (d) => { save(d); show({ text: "Backed up" }); },
    onError: () => qc.invalidateQueries({ queryKey: ["backups"] }),
  });
  const setSecond = useMutation({
    mutationFn: (path: string | null) => apiSend<BackupStatus>("PUT", "/api/backups/folder", { folder: path }),
    onSuccess: (d) => { save(d); setFolder(null); show({ text: d.folder ? "Second folder saved" : "Second folder removed" }); },
  });
  const restore = useMutation({
    mutationFn: (name: string) => apiSend<{ kept_applications: number }>("POST", `/api/backups/${name}/restore`),
    onSuccess: async () => {
      setChosen(null);
      await qc.invalidateQueries();
      show({ text: "Restored. JobiFy is paused: check it, then tap Resume on Home." });
    },
  });
  if (!s) return null;
  const problem = s.error || (s.stale ? "No backup for more than 2 days" : "") || s.folder_error;
  const meta = problem || (s.last_at ? `Last backup ${relativeTime(s.last_at)} ago · kept ${s.keep} days` : "The first backup runs a few minutes after start");

  return (
    <>
      <details className="fold upd">
        <summary className="set">
          <div className="main">
            <div className="t">Backups</div>
            <div className={`xs ${problem ? "bad-text" : "muted"}`}>{meta}</div>
          </div>
          <span className="fold-act" aria-hidden="true">Open</span>
        </summary>
        <div className="fold-body">
          <p className="xs muted">
            Your jobs, applications, answers and resumes are saved on this {machine} once a day. Passwords are not included.
          </p>
          <div className="btns">
            <button type="button" className="btn sec" disabled={now.isPending} onClick={() => now.mutate()}>
              {now.isPending ? "Backing up…" : "Back up now"}
            </button>
          </div>
          <label className="fld">
            <span className="sm">Also copy to a second folder (optional)</span>
            <input type="text" value={folder ?? s.folder ?? ""} onChange={(e) => setFolder(e.target.value)}
              placeholder="Full path, e.g. a USB drive, iCloud Drive or OneDrive" spellCheck={false} autoCapitalize="off" />
          </label>
          <p className="xs muted">A cloud folder would hold a copy of your personal details and saved answers.</p>
          {setSecond.isError && <p className="xs bad-text" role="alert">{(setSecond.error as Error).message}</p>}
          <div className="btns">
            {folder !== null && folder.trim() !== (s.folder ?? "") && (
              <button type="button" className="btn pri" disabled={setSecond.isPending} onClick={() => setSecond.mutate(folder.trim() || null)}>
                Save folder
              </button>
            )}
            {s.folder && (
              <button type="button" className="btn ter" disabled={setSecond.isPending} onClick={() => setSecond.mutate(null)}>
                Stop copying
              </button>
            )}
          </div>
          {s.backups.length > 0 && (
            <ul className="row-list" aria-label="Backups">
              {s.backups.map((b) => (
                <li key={b.name} className="row">
                  <div className="main">
                    <div className="sm">{when(b.at)}</div>
                    <div className="xs muted">{b.before_restore ? "Saved before a restore · " : ""}{size(b.size_bytes)}</div>
                  </div>
                  <button type="button" className="btn ter" aria-label={`Restore ${when(b.at)}`} onClick={() => { restore.reset(); setChosen(b); }}>
                    Restore
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </details>
      <Sheet open={chosen !== null} onClose={() => setChosen(null)} title={chosen ? `Go back to ${when(chosen.at)}?` : ""}>
        <p className="sm">
          Your jobs, answers, settings and resumes go back to that time. Changes since then are undone, except
          applications already sent: those are kept, so nothing is sent twice. Today's data is saved first, and
          JobiFy stays paused until you tap Resume.
        </p>
        {restore.isError && <p className="xs bad-text" role="alert">{(restore.error as Error).message}</p>}
        <div className="btns">
          <button type="button" className="btn pri" disabled={restore.isPending} onClick={() => chosen && restore.mutate(chosen.name)}>
            {restore.isPending ? "Restoring…" : "Restore"}
          </button>
          <button type="button" className="btn sec" onClick={() => setChosen(null)}>Cancel</button>
        </div>
      </Sheet>
    </>
  );
}
