import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiGet } from "../api/client";
import type { Profile } from "../api/types";

const MODE_LABEL: Record<string, string> = {
  remote: "Remote", hybrid: "Hybrid", office: "Office", full_time: "Full-time", contract: "Contract",
};

export const summary = (p: Profile) =>
  [p.locations.join(", "), p.work_modes.map((m) => MODE_LABEL[m] ?? m).join(", "), p.keywords.join(", ")]
    .filter(Boolean)
    .join(" · ");

export default function Profiles() {
  const { data, isError, error } = useQuery({ queryKey: ["profiles"], queryFn: () => apiGet<Profile[]>("/api/profiles") });
  return (
    <div className="screen">
      <h2>Profiles</h2>
      {isError && <p className="muted">{error instanceof Error ? error.message : "Failed to load"}</p>}
      {!data && !isError && <p className="muted">Loading…</p>}
      {data?.length === 0 && <p className="muted">No profiles yet.</p>}
      {data?.map((p) => (
        <Link key={p.id} to={`/profiles/${p.id}`} className="card row" style={{ display: "block" }}>
          <div className="t" style={{ fontWeight: 700 }}>{p.name}</div>
          <div className="xs muted">{summary(p)}</div>
        </Link>
      ))}
      <div className="btns">
        <Link to="/profiles/new" className="btn pri">+ New profile</Link>
      </div>
    </div>
  );
}
