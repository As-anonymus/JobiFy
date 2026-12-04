import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiGet } from "../api/client";
import { chipLabel } from "../api/format";
import type { Profile } from "../api/types";

export const summary = (p: Profile) =>
  [p.locations.join(", "), p.work_modes.map(chipLabel).join(", "), p.keywords.join(", ")]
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
        <Link key={p.id} to={`/profiles/${p.id}`} className="card row set">
          <div className="main">
            <div className="t">{p.name}</div>
            <div className="xs muted">{summary(p)}</div>
          </div>
          <span className="chev" aria-hidden="true">›</span>
        </Link>
      ))}
      <div className="btns">
        <Link to="/profiles/new" className="btn pri">+ New profile</Link>
      </div>
    </div>
  );
}
