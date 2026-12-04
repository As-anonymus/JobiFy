import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { apiGet } from "../api/client";
import { relativeTime } from "../api/format";
import { useDebounced } from "../hooks";
import type { ChipKind, Tracker as TrackerData } from "../api/types";
import { Chip } from "../components/Chip";
import { logoColor } from "../components/JobCard";

const FILTERS = [
  { key: "all", label: "All" },
  { key: "replied", label: "Replied" },
  { key: "interview", label: "Interview" },
  { key: "failed", label: "Failed" },
] as const;

export default function Tracker() {
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["key"]>("all");
  const [text, setText] = useState("");
  const q = useDebounced(text.trim(), 300);
  const { data, isError, error } = useQuery({
    queryKey: ["applications", filter, q],
    queryFn: () => apiGet<TrackerData>(`/api/applications?filter=${filter}&q=${encodeURIComponent(q)}`),
    placeholderData: (prev) => prev,
    refetchInterval: (q) =>
      q.state.data?.items.some((c) => c.status === "queued" || c.status === "applying") ? 5_000 : false,
  });

  return (
    <div className="screen">
      <h2>Applications</h2>
      <input
        className="search"
        type="search"
        placeholder="Search company or role"
        aria-label="Search company or role"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="filters">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            className={`chip ${filter === f.key ? "c-acc" : ""}`.trim()}
            aria-pressed={filter === f.key}
            onClick={() => setFilter(f.key)}
          >
            {f.label}
            {data ? ` ${data.counts[f.key]}` : ""}
          </button>
        ))}
      </div>
      {isError && <p className="muted">{error instanceof Error ? error.message : "Failed to load"}</p>}
      {!data && !isError && <p className="muted">Loading…</p>}
      {data && data.items.length === 0 && <p className="muted">No applications found.</p>}
      {data && data.items.length > 0 && (
        <div className="card list">
          {data.items.map((c) => (
            <Link key={c.id} to={`/tracker/${c.id}`} className="li top row">
              <div className="logo" style={{ background: logoColor(c.job.company) }}>
                {c.job.company.charAt(0).toUpperCase()}
              </div>
              <div className="main">
                <div className="t">
                  {c.job.title} · {c.job.company}
                </div>
                {c.chips.map((k) => (
                  <Chip key={k} kind={k as ChipKind} />
                ))}
              </div>
              <span className="time">{relativeTime(c.updated_at)}</span>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
