import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, apiGet, apiSend } from "../api/client";
import { INBOX_URL, relativeTime } from "../api/format";
import { freshHome, queuedMessage } from "../api/queued";
import type { ApplicationDetail as Detail, ApplicationEvent, ChipKind } from "../api/types";
import { Chip } from "../components/Chip";
import { JobCard } from "../components/JobCard";
import { useToast } from "../components/Toast";

const SETTABLE = ["applied", "interview", "rejected", "offer"];
const OUTCOMES = [
  { value: "interview", label: "Interview" },
  { value: "rejected", label: "Rejected" },
  { value: "offer", label: "Offer" },
];

function eventLabel(e: ApplicationEvent): string {
  const kind = e.kind.replace(/_/g, " ");
  return `${kind.charAt(0).toUpperCase()}${kind.slice(1)} · ${e.source}${e.detail ? ` — ${e.detail}` : ""}`;
}

export default function ApplicationDetail() {
  const { id } = useParams();
  const qc = useQueryClient();
  const toast = useToast();
  const [menu, setMenu] = useState(false);
  const { data, isError, error } = useQuery({
    queryKey: ["application", id],
    queryFn: () => apiGet<Detail>(`/api/applications/${id}`),
    refetchInterval: (q) => (["queued", "applying"].includes(q.state.data?.status ?? "") ? 5_000 : false),
  });
  const retry = useMutation({
    mutationFn: () => apiSend<Detail>("POST", `/api/applications/${id}/apply`),
    onSuccess: async (body) => {
      qc.invalidateQueries({ queryKey: ["application", id] });
      qc.invalidateQueries({ queryKey: ["applications"] });
      toast(queuedMessage(await freshHome(qc), body.job.portal));
    },
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const markApplied = useMutation({
    mutationFn: () => apiSend<Detail>("POST", `/api/applications/${id}/mark-applied`),
    onSuccess: () => {
      toast("Marked applied");
      qc.invalidateQueries({ queryKey: ["application", id] });
      qc.invalidateQueries({ queryKey: ["applications"] });
      qc.invalidateQueries({ queryKey: ["home"] });
    },
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });
  const setStatus = useMutation({
    mutationFn: (status: string) => apiSend<Detail>("POST", `/api/applications/${id}/status`, { status }),
    onSuccess: (body) => {
      qc.setQueryData(["application", id], body);
      qc.invalidateQueries({ queryKey: ["applications"] });
      qc.invalidateQueries({ queryKey: ["home"] });
    },
    onError: (e) => toast(e instanceof Error ? e.message : "Request failed"),
  });

  if (isError) {
    return (
      <div className="screen">
        <Link to="/tracker" className="back">‹ Back to Tracker</Link>
        {error instanceof ApiError && error.status === 404 ? (
          <p>Application not found</p>
        ) : (
          <p className="muted">{error instanceof Error ? error.message : "Failed to load"}</p>
        )}
      </div>
    );
  }
  if (!data) return <div className="screen"><p className="muted">Loading…</p></div>;

  const events = [...data.events].sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime());
  return (
    <div className="screen">
      <Link to="/tracker" className="back">‹ Back to Tracker</Link>
      <h2>{data.job.company}</h2>
      <JobCard
        card={data}
        actions={
          <>
            <div className="chips">{data.chips.map((k) => <Chip key={k} kind={k as ChipKind} />)}</div>
            <div className="btns">
              {(!data.invite || data.job.external_url || data.job.url !== INBOX_URL) && (
                <a className="btn" href={data.job.external_url ?? data.job.url} target="_blank" rel="noopener noreferrer">
                  Open job
                </a>
              )}
              {SETTABLE.includes(data.status) && (
                <button type="button" className="btn" onClick={() => setMenu((m) => !m)} disabled={setStatus.isPending}>
                  Set status
                </button>
              )}
            </div>
            {data.status === "failed" && (
              <>
                <div className="fail">{data.last_error || "Apply failed"}</div>
                {data.has_screenshot && (
                  <a className="shot" href={`/api/applications/${data.id}/screenshot`} target="_blank" rel="noopener noreferrer">
                    <img src={`/api/applications/${data.id}/screenshot`} alt="Screenshot of the failed apply" />
                  </a>
                )}
                <div className="btns">
                  {!data.job.external_kind && (
                    <button type="button" className="btn pri" onClick={() => retry.mutate()} disabled={retry.isPending || markApplied.isPending}>Retry</button>
                  )}
                  <button type="button" className="btn" onClick={() => markApplied.mutate()} disabled={retry.isPending || markApplied.isPending}>Mark applied</button>
                </div>
              </>
            )}
            {menu && (
              <div className="sheet" role="menu">
                {OUTCOMES.map((o) => (
                  <button
                    key={o.value}
                    type="button"
                    role="menuitem"
                    className="btn"
                    onClick={() => {
                      setMenu(false);
                      setStatus.mutate(o.value);
                    }}
                  >
                    {o.label}
                  </button>
                ))}
              </div>
            )}
          </>
        }
      />
      <h3>Timeline</h3>
      <div className={`card tl${events.length ? "" : " none"}`}>
        {events.length === 0 && <div className="muted sm">No events yet.</div>}
        {events.map((e, i) => (
          <div key={`${e.at}-${i}`}>
            {eventLabel(e)} <span className="muted">· {relativeTime(e.at)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
