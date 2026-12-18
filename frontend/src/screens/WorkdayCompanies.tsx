import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Skeleton } from "../components/Skeleton";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, apiGet, apiSend } from "../api/client";
import { relativeTime } from "../api/format";
import type { WorkdayCompany } from "../api/types";
import { useToast } from "../components/Toast";

function AddForm({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();
  const toast = useToast();
  const add = useMutation({
    mutationFn: () => apiSend<WorkdayCompany>("POST", "/api/workday/companies", { name: name.trim(), careers_url: url.trim() }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["workday-companies"] });
      toast("Company added");
      onClose();
    },
    onError: (e) =>
      setError(e instanceof ApiError && e.status === 409 ? "Already in your list" : e instanceof Error ? e.message : "Request failed"),
  });
  return (
    <div className="card sheet" role="dialog" aria-label="Add company">
      <label className="field">
        <span className="k">Name</span>
        <input value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="field">
        <span className="k">Careers URL</span>
        <input type="url" inputMode="url" placeholder="https://company.wd3.myworkdayjobs.com/Site" value={url} onChange={(e) => setUrl(e.target.value)} />
      </label>
      {error && <div className="err" role="alert">{error}</div>}
      <div className="btns">
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button
          type="button"
          className="btn pri"
          disabled={add.isPending || !name.trim() || !url.trim()}
          onClick={() => { setError(null); add.mutate(); }}
        >
          Add
        </button>
      </div>
    </div>
  );
}

function CompanyRow({ c }: { c: WorkdayCompany }) {
  const [confirming, setConfirming] = useState(false);
  const qc = useQueryClient();
  const toast = useToast();
  const refresh = () => qc.invalidateQueries({ queryKey: ["workday-companies"] });
  const fail = (e: unknown) => toast(e instanceof Error ? e.message : "Request failed");
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => apiSend<WorkdayCompany>("PATCH", `/api/workday/companies/${c.id}`, { enabled }),
    onSuccess: refresh,
    onError: fail,
  });
  const del = useMutation({
    mutationFn: () => apiSend<void>("DELETE", `/api/workday/companies/${c.id}`),
    onSuccess: () => { refresh(); toast("Deleted"); },
    onError: (e) => { setConfirming(false); fail(e); },
  });
  return (
    <div className={`row-item top co-row ${c.last_error ? "rail-failed" : c.enabled ? "rail-sent" : "rail-idle"}`}>
      <div className="main">
        <div className="co">{c.name}</div>
        <div className="sub">
          {c.host}
          {c.source === "naukri" && <> · <span>added via Naukri</span></>}
        </div>
        <div className="sub">{c.last_scan_at ? `Last scan ${relativeTime(c.last_scan_at)} ago` : "Not scanned yet"}</div>
        {c.last_error && <div className="xs err-text">{c.last_error}</div>}
        {confirming ? (
          <div className="btns">
            <button type="button" className="btn" onClick={() => setConfirming(false)}>Cancel</button>
            <button type="button" className="btn bad" disabled={del.isPending} onClick={() => del.mutate()}>Delete?</button>
          </div>
        ) : (
          <button type="button" className="link-btn" aria-label={`Delete ${c.name}`} onClick={() => setConfirming(true)}>Delete</button>
        )}
      </div>
      <input
        type="checkbox"
        role="switch"
        aria-label={`${c.name} enabled`}
        checked={c.enabled}
        disabled={toggle.isPending}
        onChange={(e) => toggle.mutate(e.target.checked)}
      />
    </div>
  );
}

export default function WorkdayCompanies() {
  const [adding, setAdding] = useState(false);
  const { data, isError, error, isPending, refetch } = useQuery({
    queryKey: ["workday-companies"],
    queryFn: () => apiGet<WorkdayCompany[]>("/api/workday/companies"),
  });
  return (
    <div className="screen profile">
      <Link to="/profile" className="back">‹ Back to Profile</Link>
      <div className="head">
        <h2>Workday companies</h2>
        <button type="button" className="pill acc" onClick={() => setAdding(true)}>+ Add company</button>
      </div>
      {adding && <AddForm onClose={() => setAdding(false)} />}
      {isPending && <Skeleton />}
      {isError && (
        <div>
          <p className="err-text" role="alert">{error instanceof Error ? error.message : "Failed to load"}</p>
          <button type="button" className="btn" onClick={() => refetch()}>Retry</button>
        </div>
      )}
      {data && data.length === 0 && <p className="muted">No companies yet.</p>}
      {data && data.length > 0 && <div className="row-list co-list">{data.map((c) => <CompanyRow key={c.id} c={c} />)}</div>}
    </div>
  );
}
