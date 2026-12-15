import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Skeleton } from "../components/Skeleton";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiGet, apiSend } from "../api/client";
import type { AppSettings, PortalSettings } from "../api/types";
import { useToast } from "../components/Toast";

type Form = Omit<PortalSettings, "portal">;
const PORTALS: [string, string][] = [["naukri", "Naukri"], ["workday", "Workday"], ["greenhouse", "Greenhouse"], ["linkedin", "LinkedIn"], ["instahyre", "Instahyre"]];

const NUM_FIELDS: [keyof Form, string][] = [
  ["scan_min_minutes", "Scan every min (min)"],
  ["scan_max_minutes", "Scan every max (min)"],
  ["gap_min_seconds", "Gap between applications min (s)"],
  ["gap_max_seconds", "Gap between applications max (s)"],
  ["daily_apply_cap", "Daily apply cap"],
];

export default function Pacing() {
  const [portal, setPortal] = useState("naukri");
  const [form, setForm] = useState<Form | null>(null);
  const [mailCap, setMailCap] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();
  const toast = useToast();

  const ps = useQuery({
    queryKey: ["portal-settings", portal],
    queryFn: () => apiGet<PortalSettings>(`/api/settings/portals/${portal}`),
  });
  const app = useQuery({ queryKey: ["app-settings"], queryFn: () => apiGet<AppSettings>("/api/settings/app") });

  useEffect(() => {
    if (ps.data) {
      const { portal: _p, ...rest } = ps.data;
      setForm(rest);
    }
  }, [ps.data]);
  useEffect(() => {
    if (app.data) setMailCap(app.data.daily_mail_cap);
  }, [app.data]);

  const switchPortal = (p: string) => {
    setPortal(p);
    setForm(null);
    setError(null);
  };

  const save = useMutation({
    mutationFn: async () => {
      await apiSend("PUT", `/api/settings/portals/${portal}`, form);
      await apiSend("PUT", "/api/settings/app", {
        daily_mail_cap: mailCap,
        tailor_enabled: app.data?.tailor_enabled ?? false,
      });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["portal-settings"] });
      qc.invalidateQueries({ queryKey: ["app-settings"] });
      qc.invalidateQueries({ queryKey: ["home"] });
      toast("Saved");
    },
    onError: (e) => setError(e instanceof Error ? e.message : "Save failed"),
  });

  const loadError = ps.error ?? app.error;
  const ready = form && mailCap !== null;
  return (
    <div className="screen">
      <Link to="/profile" className="back">‹ Back to Profile</Link>
      <h2>Pacing</h2>
      <div className="seg">
        {PORTALS.map(([p, name]) => (
          <button key={p} type="button" className={portal === p ? "on" : ""} aria-pressed={portal === p} onClick={() => switchPortal(p)}>
            {name}
          </button>
        ))}
      </div>
      {loadError && <p className="muted">{loadError instanceof Error ? loadError.message : "Failed to load"}</p>}
      {!ready && !loadError && <Skeleton />}
      {ready && (
        <div className="card">
          {NUM_FIELDS.filter(([key]) => portal !== "linkedin" || !key.startsWith("scan_")).map(([key, label]) => (
            <label className="field" key={key}>
              <span className="k">{label}</span>
              <input type="number" min={1} value={form[key]} onChange={(e) => setForm({ ...form, [key]: Number(e.target.value) })} />
            </label>
          ))}
          <div className="row2">
            <label className="field">
              <span className="k">Active from</span>
              <input type="time" value={form.active_start} onChange={(e) => setForm({ ...form, active_start: e.target.value })} />
            </label>
            <label className="field">
              <span className="k">Active until</span>
              <input type="time" value={form.active_end} onChange={(e) => setForm({ ...form, active_end: e.target.value })} />
            </label>
          </div>
          <label className="field">
            <span className="k">Daily mail cap</span>
            <input type="number" min={1} max={100} value={mailCap} onChange={(e) => setMailCap(Number(e.target.value))} />
          </label>
        </div>
      )}
      {error && <div className="err" role="alert">{error}</div>}
      <div className="btns">
        <button type="button" className="btn pri" disabled={!ready || save.isPending} onClick={() => { setError(null); save.mutate(); }}>
          Save
        </button>
      </div>
    </div>
  );
}
