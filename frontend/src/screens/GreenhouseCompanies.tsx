import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, apiGet, apiSend } from "../api/client";
import { relativeTime } from "../api/format";
import type { GreenhouseCompany } from "../api/types";
import { Skeleton } from "../components/Skeleton";
import { useToast } from "../components/Toast";

const KEY = ["greenhouse-companies"];
const ADDED_FROM: Record<string, string> = {
  naukri: "added from a Naukri job",
  linkedin: "added from a LinkedIn job",
  careers: "added from a careers job",
  linkedin_posts: "added from a LinkedIn post",
  indeed: "added from an Indeed job",
};

function AddForm({ onClose }: { onClose: () => void }) {
  const [link, setLink] = useState("");
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();
  const toast = useToast();
  const add = useMutation({
    mutationFn: () => apiSend<GreenhouseCompany>("POST", "/api/greenhouse/companies", { link: link.trim() }),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: KEY });
      toast(`${c.name} added`);
      onClose();
    },
    onError: (e) =>
      setError(e instanceof ApiError && e.status === 409 ? "Already in your list" : e instanceof Error ? e.message : "Request failed"),
  });
  return (
    <div className="card sheet" role="dialog" aria-label="Add company">
      <label className="field">
        <span className="k">Greenhouse link or board name</span>
        <input inputMode="url" placeholder="https://job-boards.greenhouse.io/company" value={link} onChange={(e) => setLink(e.target.value)} />
      </label>
      {error && <div className="err" role="alert">{error}</div>}
      <div className="btns">
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button type="button" className="btn pri" disabled={add.isPending || !link.trim()}
          onClick={() => { setError(null); add.mutate(); }}>
          Add
        </button>
      </div>
    </div>
  );
}

function CompanyRow({ c }: { c: GreenhouseCompany }) {
  const [confirming, setConfirming] = useState(false);
  const qc = useQueryClient();
  const toast = useToast();
  const refresh = () => qc.invalidateQueries({ queryKey: KEY });
  const fail = (e: unknown) => toast(e instanceof Error ? e.message : "Request failed");
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => apiSend<GreenhouseCompany>("PATCH", `/api/greenhouse/companies/${c.id}`, { enabled }),
    onSuccess: refresh,
    onError: fail,
  });
  const del = useMutation({
    mutationFn: () => apiSend<void>("DELETE", `/api/greenhouse/companies/${c.id}`),
    onSuccess: () => { refresh(); toast("Deleted"); },
    onError: (e) => { setConfirming(false); fail(e); },
  });
  return (
    <div className={`row-item top co-row ${c.last_error ? "rail-failed" : c.enabled ? "rail-sent" : "rail-idle"}`}>
      <div className="main">
        <div className="co">{c.name}</div>
        <div className="sub">
          {c.token}
          {ADDED_FROM[c.source] && <> · <span>{ADDED_FROM[c.source]}</span></>}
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
      <input type="checkbox" role="switch" aria-label={`${c.name} enabled`} checked={c.enabled}
        disabled={toggle.isPending} onChange={(e) => toggle.mutate(e.target.checked)} />
    </div>
  );
}

/** Profile → Greenhouse companies: the job boards the Greenhouse source scans. */
export default function GreenhouseCompanies() {
  const [adding, setAdding] = useState(false);
  const { data, isError, error, isPending, refetch } = useQuery({
    queryKey: KEY,
    queryFn: () => apiGet<GreenhouseCompany[]>("/api/greenhouse/companies"),
  });
  return (
    <div className="screen profile">
      <Link to="/profile" className="back">‹ Back to Profile</Link>
      <div className="head">
        <h2>Greenhouse companies</h2>
        <button type="button" className="pill acc" onClick={() => setAdding(true)}>+ Add company</button>
      </div>
      <p className="sm muted lede">Companies whose Greenhouse job boards the app checks every 6 hours. Jobs that link to a new board add it here.</p>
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
