import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Marquee } from "./Marquee";
import type { PipelineStatus } from "../api/types";

const STAGES: { key: PipelineStatus; label: string }[] = [
  { key: "applied", label: "Applied" },
  { key: "interview", label: "Interviewing" },
  { key: "offer", label: "Offer" },
  { key: "rejected", label: "Rejected" },
];

/** Applied / Interviewing / Offer / Rejected as one animated bar. A tap selects a stage and shows its tooltip; a second tap opens the Tracker on it. */
export function PipelineBar({ counts }: { counts: Record<PipelineStatus, number> }) {
  const navigate = useNavigate();
  const [sel, setSel] = useState<PipelineStatus | null>(null);
  const total = STAGES.reduce((n, s) => n + counts[s.key], 0);
  const pct = (n: number) => (total > 0 ? `${Math.round((n / total) * 100)}%` : "—");
  const tap = (key: PipelineStatus) => (sel === key ? navigate(`/tracker?status=${key}`) : setSel(key));
  const picked = STAGES.find((s) => s.key === sel);
  return (
    <div className="card pipe">
      <div className="pipe-bar" aria-hidden="true">
        {total > 0 &&
          STAGES.filter((s) => counts[s.key] > 0).map((s) => (
            <button key={s.key} type="button" tabIndex={-1} className={`bg-st-${s.key}${sel === s.key ? " sel" : ""}${sel && sel !== s.key ? " dim" : ""}`} style={{ flexGrow: counts[s.key] }} onClick={() => tap(s.key)} />
          ))}
      </div>
      <div className="pipe-tip" role="status">
        {picked && <span role="tooltip">{picked.label}: {counts[picked.key]} ({pct(counts[picked.key])}). Tap again to open the Tracker.</span>}
      </div>
      <div className="pipe-keys">
        {STAGES.map((s) => (
          <button key={s.key} type="button" className="pipe-key" aria-pressed={sel === s.key} onClick={() => tap(s.key)}>
            <b className={`st-${s.key}`}>{counts[s.key]}</b>
            <span><i className={`bg-st-${s.key}`} aria-hidden="true" /><Marquee>{s.label}</Marquee> <em>{pct(counts[s.key])}</em></span>
          </button>
        ))}
      </div>
    </div>
  );
}
