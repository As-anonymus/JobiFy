import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, CircleHelp, Clock, Mail, MessageSquareReply, Radar, RefreshCw, type LucideIcon } from "lucide-react";
import { useRef } from "react";
import { Link } from "react-router-dom";
import { apiGet } from "../api/client";
import { relativeTime } from "../api/format";
import type { ActivityItem } from "../api/types";
import { EmptyState } from "./EmptyState";
import { ErrorState } from "./ErrorState";
import { Marquee } from "./Marquee";
import { Skeleton } from "./Skeleton";

const KINDS: Record<string, { icon: LucideIcon; tone: string }> = {
  applied: { icon: CheckCircle2, tone: "ok" },
  queued: { icon: Clock, tone: "acc" },
  failed: { icon: AlertTriangle, tone: "bad" },
  needs_answer: { icon: CircleHelp, tone: "warn" },
  mail_sent: { icon: Mail, tone: "acc" },
  viewed: { icon: Mail, tone: "muted" },
  replied: { icon: MessageSquareReply, tone: "vio" },
  replied_probable: { icon: MessageSquareReply, tone: "vio" },
  status_set: { icon: RefreshCw, tone: "acc" },
  scan: { icon: Radar, tone: "muted" },
};

/** The last 30 events, newest first; the server writes the text. Polls every 30 s; items that arrive after the first load slide in. */
export function ActivityFeed() {
  const q = useQuery({ queryKey: ["activity"], queryFn: () => apiGet<ActivityItem[]>("/api/activity?limit=30"), refetchInterval: 30_000 });
  const seen = useRef<Set<string> | null>(null);
  if (q.isError && !q.data) return <ErrorState title="Couldn't load activity" message={q.error instanceof Error ? q.error.message : undefined} onRetry={() => q.refetch()} />;
  if (!q.data) return <Skeleton block lines={3} />;
  if (q.data.length === 0) return <EmptyState icon={Radar} title="No activity yet" hint="Scans and applications will show up here as they happen." />;
  const before = seen.current;
  seen.current = new Set(q.data.map((i) => i.id));
  return (
    <ul className="card feed" aria-label="Recent activity">
      {q.data.map((i) => {
        const { icon: Icon, tone } = KINDS[i.kind] ?? KINDS.scan;
        const body = (
          <>
            <span className={`fi ${tone}`} aria-hidden="true"><Icon size={16} /></span>
            <span className="ft"><Marquee>{i.text}</Marquee></span>
            <span className="time">{relativeTime(i.at)} ago</span>
          </>
        );
        return (
          <li key={i.id} className={before && !before.has(i.id) ? "slide-in" : undefined}>
            {i.app_id != null ? <Link className="fr" to={`/job/${i.app_id}`}>{body}</Link> : <div className="fr">{body}</div>}
          </li>
        );
      })}
    </ul>
  );
}
