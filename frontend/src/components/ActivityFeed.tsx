import { useQuery } from "@tanstack/react-query";
import { Radar } from "lucide-react";
import { Link } from "react-router-dom";
import { apiGet } from "../api/client";
import { relativeTime } from "../api/format";
import type { ActivityItem } from "../api/types";
import { EmptyState } from "./EmptyState";
import { ErrorState } from "./ErrorState";
import { Skeleton } from "./Skeleton";

/** The mark at the start of a row: the same marks as the Home board, coloured by what happened. */
const TONES: Record<string, string> = {
  applied: "go",
  failed: "stop",
  needs_answer: "sig",
  replied: "wire",
  replied_probable: "wire",
};

/** The last 30 events, newest first; the server writes the text. Polls every 30 s. */
export function ActivityFeed() {
  const q = useQuery({ queryKey: ["activity"], queryFn: () => apiGet<ActivityItem[]>("/api/activity?limit=30"), refetchInterval: 30_000 });
  if (q.isError && !q.data) return <ErrorState title="Couldn't load activity" message={q.error instanceof Error ? q.error.message : undefined} onRetry={() => q.refetch()} />;
  if (!q.data) return <Skeleton block lines={3} />;
  if (q.data.length === 0) return <EmptyState icon={Radar} title="No activity yet" hint="Scans and applications will show up here as they happen." />;
  return (
    <ul className="row-list bare feed" aria-label="Recent activity">
      {q.data.map((i) => {
        const body = (
          <>
            <i className={`bd-t ${TONES[i.kind] ?? "idle"}`} aria-hidden="true" />
            <span className="ft">{i.text}</span>
            <span className="end">{relativeTime(i.at)} ago</span>
          </>
        );
        return (
          <li key={i.id}>
            {i.app_id != null ? <Link className="row-item fr" to={`/job/${i.app_id}`}>{body}</Link> : <div className="row-item fr">{body}</div>}
          </li>
        );
      })}
    </ul>
  );
}
